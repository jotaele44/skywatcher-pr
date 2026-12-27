// Rendered from thehub-pr/federation-templates/gui/runtime-receipt.mjs.
// Edit the template there and re-render (tools/render_federation_templates.py);
// do not hand-edit this file — template-drift.yml fails the build if you do.
//
// Runtime receipt recorder. The rule it serves is in thehub-pr
// federation-audit/README.md, "Runtime receipts": a runtime dimension of the GUI
// backend contract clears only when a receipt shows it was observed in a browser
// against this repository's own seeded backend. Two halves:
//
//   check()          called by a Playwright spec around one observation. It
//                    records the outcome on the running test, then rethrows a
//                    failure so the test fails too.
//   default export   a Playwright reporter that collects those records and writes
//                    the receipt (federation.gui-runtime-receipt/1.0).
//
// The reporter writes nothing it cannot stand behind. It refuses to write at all
// when a project retries (a receipt counts first attempts only), when a check id
// repeats, when no check ran, when the working tree differs from HEAD in a path
// the receipt is bound to, or when the output path leaves the repository. A test
// that failed without recording a failing check is a failure nobody attributed,
// so it turns every dimension to FAIL. So does an error outside any test (global
// setup or teardown, a file that failed to load) and a run that ends failed with
// no failing test to explain it.
//
// Reporter options (in the Playwright config):
//   outputFile   where to write, relative to the repository root
//                (default .federation/runtime-receipt.json); the environment
//                variable RUNTIME_RECEIPT_OUT overrides it. Either way the path
//                must resolve inside the repository, with symlinks followed:
//                the reporter writes nothing anywhere else on disk.
//   boundPaths   paths, beyond the contract's discovery roots, whose content the
//                observations depend on: the spec, this config, this helper, the
//                seed data, the frontend lockfile. Relative to the repository
//                root; "./a/" is recorded as "a" and "." means the whole tree.

import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "@playwright/test";

const SCHEMA_VERSION = "federation.gui-runtime-receipt/1.0";
const ATTACHMENT = "runtime-receipt-check";
const DEFAULT_OUTPUT = ".federation/runtime-receipt.json";
const CONTRACT = ".federation/gui_backend_contract.json";
const KINDS = {
  data: ["route_backend_data"],
  identity: ["identity_round_trip"],
  geometry: ["geometry_round_trip", "geometry_absent"],
  device: ["device_route"],
};
const DIMENSIONS = Object.keys(KINDS);
const DEVICES = ["desktop", "mobile_web"];
const ANSI = new RegExp(`${String.fromCharCode(27)}\\[[0-9;]*m`, "g");

function firstLine(error) {
  const text = String(error?.message ?? error).replace(ANSI, "");
  return text.split("\n").find((line) => line.trim())?.trim().slice(0, 500) ?? "failed";
}

/**
 * Record one runtime observation.
 *
 * @param {"data"|"identity"|"geometry"|"device"} dimension
 * @param {{id: string, kind: string, target: string, device?: string}} meta
 *   `device` defaults to the project's `metadata.runtimeDevice`.
 * @param {() => Promise<string|void>} observe  throws when the observation
 *   fails; may return a short detail string.
 */
export async function check(dimension, meta, observe) {
  const { id, kind, target } = meta;
  if (!KINDS[dimension]?.includes(kind)) {
    throw new Error(`runtime receipt: ${kind} is not a ${dimension} check kind`);
  }
  if (!id || !target) {
    throw new Error("runtime receipt: a check needs an id and a target");
  }
  const info = test.info();
  const record = { dimension, id, kind, target };
  if (kind === "device_route") {
    const device = meta.device ?? info.project.metadata?.runtimeDevice;
    if (!DEVICES.includes(device)) {
      throw new Error(`runtime receipt: ${id} needs a device class (${DEVICES.join(" or ")})`);
    }
    record.device = device;
  }
  const attach = () =>
    info.attach(ATTACHMENT, { body: JSON.stringify(record), contentType: "application/json" });
  let detail;
  try {
    detail = await observe();
  } catch (error) {
    record.outcome = "fail";
    record.detail = firstLine(error);
    await attach();
    throw error;
  }
  record.outcome = "pass";
  if (typeof detail === "string" && detail) record.detail = detail.slice(0, 500);
  await attach();
}

function git(cwd, ...args) {
  return execFileSync("git", args, { cwd, encoding: "utf8" });
}

// The form `git diff --name-only` prints, which is what the auditor compares
// against; null for a path that is absolute or leaves the repository.
function canonical(item) {
  const text = String(item).trim().replaceAll("\\", "/");
  if (!text || text.startsWith("/") || /^[A-Za-z]:/.test(text)) return null;
  const clean = path.posix.normalize(text).replace(/\/+$/, "") || ".";
  return clean === ".." || clean.startsWith("../") ? null : clean;
}

function normalise(paths) {
  return [...new Set(paths.map(canonical).filter((item) => item !== null))].sort();
}

// Where a write to `file` really lands once symlinks are followed: the deepest
// part of the path that exists, resolved, with the missing rest appended (a
// write creates that rest as plain directories and a plain file). A link that
// points nowhere still exists, so it is resolved, not skipped. null when the
// existing part cannot be resolved: a dangling or looping link, or a file
// where a directory should be.
function landing(file) {
  try {
    const missing = [];
    let probe = file;
    while (!fs.lstatSync(probe, { throwIfNoEntry: false })) {
      const parent = path.dirname(probe);
      if (parent === probe) return null;
      missing.unshift(path.basename(probe));
      probe = parent;
    }
    return path.join(fs.realpathSync(probe), ...missing);
  } catch {
    return null;
  }
}

export default class RuntimeReceiptReporter {
  constructor(options = {}) {
    this.options = options;
    this.records = [];
    this.specs = new Set();
    this.unattributed = [];
    this.runErrors = [];
    this.problems = [];
  }

  printsToStdio() {
    return false;
  }

  onBegin(config) {
    this.config = config;
    const configDir = config.configFile ? path.dirname(config.configFile) : config.rootDir;
    // git prints forward slashes on Windows too; resolve() gives the native form
    // that path.resolve() and the inside-the-repository check below compare to.
    this.root = path.resolve(git(configDir, "rev-parse", "--show-toplevel").trim());
    const contract = JSON.parse(fs.readFileSync(path.join(this.root, CONTRACT), "utf8"));
    this.repository = contract.repository;
    const discovery = contract.discovery ?? {};
    this.watched = normalise(
      [
        "backend_roots",
        "frontend_roots",
        "route_files",
        "navigation_files",
        "existing_gui_capability_manifests",
      ].flatMap((key) => discovery[key] ?? []),
    );
    const bound = this.options.boundPaths ?? [];
    const outside = bound.filter((item) => canonical(item) === null);
    if (outside.length) {
      this.problems.push(`boundPaths must be relative to the repository root: ${outside.join(", ")}`);
    }
    this.boundPaths = normalise(bound);
    if (this.boundPaths.length === 0) {
      this.problems.push("the reporter has no boundPaths");
    }
    for (const project of config.projects) {
      if (project.retries !== 0) {
        this.problems.push(
          `project ${project.name} retries ${project.retries} time(s); a receipt counts first attempts only`,
        );
      }
    }
    this.head = git(this.root, "rev-parse", "HEAD").trim();
  }

  dirtyPaths() {
    const status = git(this.root, "status", "--porcelain", "--", ...this.watched, ...this.boundPaths);
    return status.split("\n").filter((line) => line.trim());
  }

  onError(error) {
    this.runErrors.push(firstLine(error));
  }

  onTestEnd(testCase, result) {
    const records = result.attachments
      .filter((item) => item.name === ATTACHMENT && item.body)
      .map((item) => JSON.parse(item.body.toString("utf8")));
    this.records.push(...records);
    if (records.length) {
      this.specs.add(path.relative(this.root, testCase.location.file).split(path.sep).join("/"));
    }
    const finished = result.status === "passed" || result.status === "skipped";
    if (!finished && !records.some((record) => record.outcome === "fail")) {
      const title = testCase.titlePath().filter(Boolean).join(" › ");
      this.unattributed.push(`${title}: ${result.status}`);
    }
  }

  receipt() {
    const dimensions = {};
    for (const { dimension, ...entry } of this.records) {
      (dimensions[dimension] ??= { result: "PASS", checks: [] }).checks.push(entry);
    }
    const ordered = {};
    for (const name of DIMENSIONS.filter((item) => dimensions[item])) {
      const body = dimensions[name];
      body.checks.sort((a, b) => a.id.localeCompare(b.id));
      const failed = body.checks.some((entry) => entry.outcome !== "pass");
      body.result = failed || this.unattributed.length ? "FAIL" : "PASS";
      ordered[name] = body;
    }
    const { GITHUB_SERVER_URL: server, GITHUB_REPOSITORY: repo, GITHUB_RUN_ID: runId } = process.env;
    const run = { kind: process.env.CI ? "ci" : "local" };
    if (server && repo && runId) run.url = `${server}/${repo}/actions/runs/${runId}`;
    return {
      schema_version: SCHEMA_VERSION,
      repository: this.repository,
      subject_commit: this.head,
      generated_at: new Date().toISOString(),
      generator: {
        tool: "playwright",
        version: this.config.version,
        spec: [...this.specs].sort().join(" "),
        projects: this.config.projects.map((project) => project.name),
      },
      run,
      bound_paths: this.boundPaths,
      dimensions: ordered,
    };
  }

  onEnd(result) {
    if (!this.config) return undefined;
    const explained = this.unattributed.length || this.records.some((record) => record.outcome === "fail");
    this.unattributed.push(...this.runErrors.map((message) => `outside any test: ${message}`));
    if (result.status === "failed" && !explained && !this.runErrors.length) {
      this.unattributed.push("the run ended failed with no failing test");
    }
    const problems = [...this.problems];
    if (result.status === "interrupted" || result.status === "timedout") {
      problems.push(`the run ended ${result.status}`);
    }
    const ids = this.records.map((record) => record.id);
    const repeated = [...new Set(ids.filter((id, index) => ids.indexOf(id) !== index))];
    if (repeated.length) problems.push(`check ids repeat: ${repeated.join(", ")}`);
    if (this.records.length === 0) problems.push("no check was recorded");
    if (git(this.root, "rev-parse", "HEAD").trim() !== this.head) {
      problems.push("HEAD moved during the run");
    }
    const dirty = this.dirtyPaths();
    if (dirty.length) {
      problems.push(`the tree differs from ${this.head} in watched or bound paths: ${dirty.join("; ")}`);
    }
    if (problems.length) {
      console.error(`runtime receipt: not written\n  - ${problems.join("\n  - ")}`);
      return { status: "failed" };
    }
    const target = process.env.RUNTIME_RECEIPT_OUT || this.options.outputFile || DEFAULT_OUTPUT;
    const output = path.resolve(this.root, target);
    // The option and the environment variable choose a file inside the
    // repository, never a path elsewhere on disk.
    if (!output.startsWith(this.root + path.sep)) {
      console.error(`runtime receipt: not written\n  - the output path must be inside the repository: ${target}`);
      return { status: "failed" };
    }
    // path.resolve() does not follow symlinks, so a linked directory on the way,
    // or an existing link at the output path, could still send the write
    // elsewhere. Follow them and compare where the file really lands.
    const landed = landing(output);
    if (!landed?.startsWith(fs.realpathSync(this.root) + path.sep)) {
      const reason = landed ? `a symlink leads outside the repository, to ${landed}` : "a symlink on it cannot be resolved";
      console.error(`runtime receipt: not written\n  - the output path must be inside the repository: ${target}: ${reason}`);
      return { status: "failed" };
    }
    const receipt = this.receipt();
    fs.mkdirSync(path.dirname(output), { recursive: true });
    fs.writeFileSync(output, `${JSON.stringify(receipt, null, 2)}\n`);
    const summary = Object.entries(receipt.dimensions)
      .map(([name, body]) => `${name} ${body.result} (${body.checks.length})`)
      .join(", ");
    console.log(`runtime receipt: wrote ${path.relative(this.root, output)}: ${summary}`);
    if (this.unattributed.length) {
      console.error(
        `runtime receipt: failures recorded no failing check, so every dimension is FAIL:\n  - ${this.unattributed.join("\n  - ")}`,
      );
      return { status: "failed" };
    }
    return undefined;
  }
}
