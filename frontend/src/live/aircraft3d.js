// Aircraft, trails and drop lines at altitude for the /live map's 3D mode.
//
// MapLibre symbols always sit on the ground, so 3D mode draws its own geometry
// in one custom layer: instanced quads for aircraft (the same silhouettes as the
// flat map), and instanced screen-width lines for trails and for the vertical
// line from each aircraft to the ground. Heights use the same exaggeration as
// the terrain, so an aircraft and the mountain under it stay in proportion.
import { createAircraftImages } from "./aircraftIcons.js";
import { SHAPES, altitudeHsl } from "./aircraftModel.js";

const EARTH_CIRCUMFERENCE_M = 40_075_016.686;
const FT_TO_M = 0.3048;
const ICON_PX = 34;
const PICK_PX = 18;
const LINE_FLOATS = 11; // a.xyz, b.xyz, rgba, width
const ICON_FLOATS = 14; // xyz, track, rgba, outline rgb, size, shape, outline weight

export function mercatorPoint(lon, lat, altitudeM = 0) {
  const phi = (Math.max(-85, Math.min(85, lat)) * Math.PI) / 180;
  return [
    (lon + 180) / 360,
    (1 - Math.asinh(Math.tan(phi)) / Math.PI) / 2,
    altitudeM / (EARTH_CIRCUMFERENCE_M * Math.cos(phi)),
  ];
}

/** Height in metres for a reported altitude, or null when none was reported. */
export function altitudeMeters(alt) {
  if (alt === "ground") return 0;
  return typeof alt === "number" && Number.isFinite(alt) ? alt * FT_TO_M : null;
}

export function hslToRgb({ h, s, l }) {
  const sat = s / 100;
  const light = l / 100;
  const a = sat * Math.min(light, 1 - light);
  const channel = (n) => {
    const k = (n + h / 30) % 12;
    return light - a * Math.max(-1, Math.min(k - 3, 9 - k, 1));
  };
  return [channel(0), channel(8), channel(4)];
}

const colorOf = (alt) => hslToRgb(altitudeHsl(alt));

/**
 * Column-major matrix times (x, y, z, 1), in CSS pixels of the canvas.
 * Returns null for points behind the camera.
 */
export function projectToScreen(matrix, [x, y, z], width, height) {
  const w = matrix[3] * x + matrix[7] * y + matrix[11] * z + matrix[15];
  if (w <= 0) return null;
  const cx = matrix[0] * x + matrix[4] * y + matrix[8] * z + matrix[12];
  const cy = matrix[1] * x + matrix[5] * y + matrix[9] * z + matrix[13];
  return { x: ((cx / w + 1) / 2) * width, y: ((1 - cy / w) / 2) * height };
}

// The matrix with its origin moved to ``anchor``: positions near the anchor then
// keep their precision as 32-bit floats when zoomed in.
/** @param {ArrayLike<number>} matrix @param {number[]} anchor */
export function anchoredMatrix(matrix, [x, y]) {
  const out = Float32Array.from(matrix);
  for (let i = 0; i < 4; i += 1) out[12 + i] = matrix[i] * x + matrix[4 + i] * y + matrix[12 + i];
  return out;
}

const LINE_VERTEX = `#version 300 es
precision highp float;
uniform mat4 u_matrix;
uniform vec2 u_viewport;
in vec2 a_corner;
in vec3 a_from;
in vec3 a_to;
in vec4 a_color;
in float a_width;
out vec4 v_color;
void main() {
  vec4 from = u_matrix * vec4(a_from, 1.0);
  vec4 to = u_matrix * vec4(a_to, 1.0);
  float near = 1e-4;
  if (from.w < near && to.w < near) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
  if (from.w < near) from = mix(to, from, (to.w - near) / (to.w - from.w));
  if (to.w < near) to = mix(from, to, (from.w - near) / (from.w - to.w));
  vec2 along = (to.xy / to.w - from.xy / from.w) * u_viewport;
  vec2 dir = length(along) > 1e-6 ? normalize(along) : vec2(1.0, 0.0);
  vec4 at = mix(from, to, a_corner.x);
  at.xy += vec2(-dir.y, dir.x) * a_corner.y * a_width / u_viewport * at.w;
  at.z = 0.0;
  gl_Position = at;
  v_color = a_color;
}`;

const LINE_FRAGMENT = `#version 300 es
precision mediump float;
in vec4 v_color;
out vec4 color;
void main() { color = vec4(v_color.rgb * v_color.a, v_color.a); }`;

const ICON_VERTEX = `#version 300 es
precision highp float;
uniform mat4 u_matrix;
uniform float u_unitsPerPixel;
uniform float u_centerW;
uniform float u_shapes;
in vec2 a_corner;
in vec3 a_at;
in float a_track;
in vec4 a_color;
in vec3 a_outline;
in float a_size;
in float a_shape;
in float a_weight;
out vec2 v_uv;
out vec4 v_color;
out vec3 v_outline;
out float v_weight;
void main() {
  float depth = (u_matrix * vec4(a_at, 1.0)).w;
  float s = sin(a_track), c = cos(a_track);
  vec2 offset = vec2(a_corner.x * c - a_corner.y * s, a_corner.x * s + a_corner.y * c);
  float size = a_size * u_unitsPerPixel * max(depth, 0.0) / u_centerW;
  gl_Position = u_matrix * vec4(a_at.xy + offset * size, a_at.z, 1.0);
  gl_Position.z = 0.0;
  v_uv = vec2((a_shape + a_corner.x * 0.5 + 0.5) / u_shapes, a_corner.y * 0.5 + 0.5);
  v_color = a_color;
  v_outline = a_outline;
  v_weight = a_weight;
}`;

const ICON_FRAGMENT = `#version 300 es
precision mediump float;
uniform sampler2D u_icons;
in vec2 v_uv;
in vec4 v_color;
in vec3 v_outline;
in float v_weight;
out vec4 color;
void main() {
  float d = texture(u_icons, v_uv).a;
  float soft = max(fwidth(d), 0.02);
  float fill = smoothstep(0.75 - soft, 0.75 + soft, d);
  float edge = smoothstep(0.75 - v_weight - soft, 0.75 - v_weight + soft, d);
  color = vec4(mix(v_outline, v_color.rgb, fill), 1.0) * edge * v_color.a;
}`;

function program(gl, vertex, fragment) {
  const created = gl.createProgram();
  for (const [type, text] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, text);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(`3D shader: ${gl.getShaderInfoLog(shader)}`);
    gl.attachShader(created, shader);
    gl.deleteShader(shader);
  }
  gl.linkProgram(created);
  if (!gl.getProgramParameter(created, gl.LINK_STATUS)) throw new Error(`3D program: ${gl.getProgramInfoLog(created)}`);
  return created;
}

function iconAtlas(gl) {
  const images = new Map(createAircraftImages().map(({ id, image }) => [id, image]));
  const { width, height } = images.get(`sw-ac-${SHAPES[0]}`);
  const pixels = new Uint8Array(width * SHAPES.length * height * 4);
  SHAPES.forEach((shape, column) => {
    const { data } = images.get(`sw-ac-${shape}`);
    for (let row = 0; row < height; row += 1) {
      pixels.set(data.subarray(row * width * 4, (row + 1) * width * 4), (row * SHAPES.length + column) * width * 4);
    }
  });
  const texture = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, texture);
  // MapLibre leaves its own unpack settings behind.
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, width * SHAPES.length, height, 0, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
  for (const [key, value] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) {
    gl.texParameteri(gl.TEXTURE_2D, key, value);
  }
  return texture;
}

/** Instance attributes: [name, component count] in buffer order. */
function instancedArray(gl, prog, quad, attributes, floats) {
  const vao = gl.createVertexArray();
  const buffer = gl.createBuffer();
  gl.bindVertexArray(vao);
  gl.bindBuffer(gl.ARRAY_BUFFER, quad);
  const corner = gl.getAttribLocation(prog, "a_corner");
  gl.enableVertexAttribArray(corner);
  gl.vertexAttribPointer(corner, 2, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  let offset = 0;
  for (const [name, size] of attributes) {
    const location = gl.getAttribLocation(prog, name);
    gl.enableVertexAttribArray(location);
    gl.vertexAttribPointer(location, size, gl.FLOAT, false, floats * 4, offset * 4);
    gl.vertexAttribDivisor(location, 1);
    offset += size;
  }
  gl.bindVertexArray(null);
  return { vao, buffer, count: 0 };
}

/**
 * MapLibre custom layer. ``setScene`` takes plain aircraft records and trails;
 * everything else (buffers, projection, labels, picking) stays in here.
 */
export class Aircraft3DLayer {
  constructor(id = "sw-aircraft-3d") {
    this.id = id;
    this.type = "custom";
    this.renderingMode = "3d";
    this.aircraft = [];
    this.trails = [];
    this.points = []; // labelled points along a track
    this.showAircraft = true;
    this.showTrails = true;
    this.exaggeration = 1;
    this.placed = []; // drawn aircraft: { hex, at: mercator, label, selected, ac, ground }
    this.notes = [];
    this.matrix = null;
    this.anchor = [0, 0];
    this.dirty = true;
    this.error = null;
  }

  onAdd(map, gl) {
    this.map = map;
    this.gl = gl;
    this.labels = globalThis.document?.createElement("canvas") || null;
    if (this.labels) {
      this.labels.className = "live-3d-labels";
      this.labels.setAttribute("aria-hidden", "true");
      Object.assign(this.labels.style, { position: "absolute", inset: "0", pointerEvents: "none" });
      map.getCanvasContainer().appendChild(this.labels);
    }
    this.lineProgram = program(gl, LINE_VERTEX, LINE_FRAGMENT);
    this.iconProgram = program(gl, ICON_VERTEX, ICON_FRAGMENT);
    const quad = (values) => {
      const buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(values), gl.STATIC_DRAW);
      return buffer;
    };
    this.quads = [quad([0, -1, 1, -1, 0, 1, 1, 1]), quad([-1, -1, 1, -1, -1, 1, 1, 1])];
    this.lines = instancedArray(gl, this.lineProgram, this.quads[0], [["a_from", 3], ["a_to", 3], ["a_color", 4], ["a_width", 1]], LINE_FLOATS);
    this.icons = instancedArray(gl, this.iconProgram, this.quads[1], [["a_at", 3], ["a_track", 1], ["a_color", 4], ["a_outline", 3], ["a_size", 1], ["a_shape", 1], ["a_weight", 1]], ICON_FLOATS);
    this.texture = iconAtlas(gl);
    this.dirty = true;
  }

  onRemove(_map, gl) {
    this.labels?.remove();
    this.labels = null;
    for (const item of [this.lines, this.icons]) {
      gl.deleteVertexArray(item.vao);
      gl.deleteBuffer(item.buffer);
    }
    for (const buffer of this.quads) gl.deleteBuffer(buffer);
    gl.deleteTexture(this.texture);
    gl.deleteProgram(this.lineProgram);
    gl.deleteProgram(this.iconProgram);
    this.matrix = null;
    this.map = null;
    this.gl = null;
  }

  /** @param {{aircraft?: any[], trails?: {points: any[]}[], points?: any[], exaggeration?: number, showAircraft?: boolean, showTrails?: boolean}} scene */
  setScene(scene) {
    Object.assign(this, scene, { dirty: true });
    this.map?.triggerRepaint();
  }

  groundAt(ac) {
    // MapLibre's answer already includes the exaggeration.
    return (this.map.queryTerrainElevation?.([ac.lon, ac.lat]) || 0) / this.exaggeration;
  }

  /** Whether newly loaded elevation tiles moved the foot of a drop line. */
  groundMoved() {
    if (!this.map || this.dirty) return false;
    this.dirty = this.placed.some((item) => Math.abs(this.groundAt(item.ac) - item.ground) > 5);
    return this.dirty;
  }

  build() {
    const center = this.map.getCenter();
    this.anchor = mercatorPoint(center.lng, center.lat);
    const [ax, ay] = this.anchor;
    const at = (lon, lat, meters) => mercatorPoint(lon, lat, meters * this.exaggeration);
    const lines = [];
    const line = (from, to, rgb, alpha, width) => lines.push(from[0] - ax, from[1] - ay, from[2], to[0] - ax, to[1] - ay, to[2], ...rgb, alpha, width);

    for (const { points } of this.showTrails ? this.trails : []) {
      for (let i = 1; i < points.length; i += 1) {
        const a = points[i - 1];
        const b = points[i];
        if (b.new_leg || (a.t && b.t && b.t - a.t > 600_000)) continue;
        // A point without an altitude borrows its neighbour's instead of dropping to the ground.
        const za = altitudeMeters(a.alt) ?? altitudeMeters(b.alt);
        const zb = altitudeMeters(b.alt) ?? za;
        if (za === null || zb === null) continue;
        line(at(a.lon, a.lat, za), at(b.lon, b.lat, zb), colorOf(b.alt), b.stale ? 0.4 : 0.9, 1.6);
      }
    }

    const icons = [];
    this.placed = [];
    for (const ac of this.showAircraft ? this.aircraft : []) {
      const meters = altitudeMeters(ac.alt_baro);
      const ground = this.groundAt(ac);
      const height = ac.alt_baro === "ground" || meters === null ? ground : meters;
      const position = at(ac.lon, ac.lat, height);
      const rgb = colorOf(ac.alt_baro);
      if (height > ground) line(position, at(ac.lon, ac.lat, ground), ac.selected ? [1, 1, 1] : rgb, ac.selected ? 0.9 : 0.45, ac.selected ? 1.4 : 0.9);
      const outline = ac.emergency ? [1, 0.12, 0.12] : ac.selected ? [1, 1, 1] : [0, 0, 0];
      icons.push(
        position[0] - ax, position[1] - ay, position[2], ((ac.track || 0) * Math.PI) / 180,
        ...rgb, ac.opacity ?? 1, ...outline, ICON_PX / 2, Math.max(0, SHAPES.indexOf(ac.shape || "unknown")),
        ac.selected || ac.emergency ? 0.3 : 0.16,
      );
      this.placed.push({ hex: ac.hex, at: position, label: ac.label, selected: ac.selected, ac, ground });
    }
    this.notes = (this.showTrails ? this.points : []).map((p) => ({ at: at(p.lon, p.lat, altitudeMeters(p.alt) ?? 0), label: p.label, selected: false }));
    const { gl } = this;
    const upload = (target, values, floats) => {
      gl.bindBuffer(gl.ARRAY_BUFFER, target.buffer);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(values), gl.DYNAMIC_DRAW);
      target.count = values.length / floats;
    };
    upload(this.lines, lines, LINE_FLOATS);
    upload(this.icons, icons, ICON_FLOATS);
    this.dirty = false;
  }

  render(gl, args) {
    // Drawing errors must not take the whole map down with them.
    try {
      this.draw(gl, args.defaultProjectionData.mainMatrix);
    } catch (error) {
      if (!this.error) this.map?.fire("error", { error, sourceId: this.id });
      this.error = error;
    }
  }

  draw(gl, matrix) {
    if (this.error) return;
    if (this.dirty) this.build();
    this.matrix = matrix;
    const canvas = this.map.getCanvas();
    const size = this.map.transform?.worldSize || 512 * 2 ** this.map.getZoom();
    const anchored = anchoredMatrix(matrix, this.anchor);
    const center = this.map.getCenter();
    const [cx, cy] = mercatorPoint(center.lng, center.lat);
    const centerW = matrix[3] * cx + matrix[7] * cy + matrix[15];

    gl.disable(gl.DEPTH_TEST); // an aircraft behind a ridge must stay visible
    gl.disable(gl.STENCIL_TEST);
    gl.disable(gl.CULL_FACE);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

    gl.useProgram(this.lineProgram);
    gl.uniformMatrix4fv(gl.getUniformLocation(this.lineProgram, "u_matrix"), false, anchored);
    gl.uniform2f(gl.getUniformLocation(this.lineProgram, "u_viewport"), canvas.clientWidth, canvas.clientHeight);
    gl.bindVertexArray(this.lines.vao);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, this.lines.count);

    gl.useProgram(this.iconProgram);
    const uniform = (name) => gl.getUniformLocation(this.iconProgram, name);
    gl.uniformMatrix4fv(uniform("u_matrix"), false, anchored);
    gl.uniform1f(uniform("u_unitsPerPixel"), 1 / size);
    gl.uniform1f(uniform("u_centerW"), centerW);
    gl.uniform1f(uniform("u_shapes"), SHAPES.length);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, this.texture);
    gl.uniform1i(uniform("u_icons"), 0);
    gl.bindVertexArray(this.icons.vao);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, this.icons.count);
    gl.bindVertexArray(null);
    this.drawLabels(canvas);
  }

  drawLabels(canvas) {
    const ctx = this.labels?.getContext("2d");
    if (!ctx) return;
    const { clientWidth: width, clientHeight: height } = canvas;
    const ratio = globalThis.devicePixelRatio || 1;
    if (this.labels.width !== Math.round(width * ratio) || this.labels.height !== Math.round(height * ratio)) {
      this.labels.width = Math.round(width * ratio);
      this.labels.height = Math.round(height * ratio);
      Object.assign(this.labels.style, { width: `${width}px`, height: `${height}px` });
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.font = "11px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.lineWidth = 3;
    ctx.strokeStyle = "#000";
    ctx.fillStyle = "#fff";
    const taken = [];
    for (const item of [...this.placed, ...this.notes].sort((a, b) => Number(b.selected) - Number(a.selected))) {
      if (!item.label) continue;
      const point = projectToScreen(this.matrix, item.at, width, height);
      if (!point || point.x < 0 || point.y < 0 || point.x > width || point.y > height) continue;
      const rows = item.label.split("\n");
      const box = [point.x - 34, point.y + 14, point.x + 34, point.y + 16 + rows.length * 13];
      if (!item.selected && taken.some((t) => box[0] < t[2] && box[2] > t[0] && box[1] < t[3] && box[3] > t[1])) continue;
      taken.push(box);
      rows.forEach((row, i) => {
        ctx.strokeText(row, point.x, point.y + 25 + i * 13);
        ctx.fillText(row, point.x, point.y + 25 + i * 13);
      });
    }
  }

  /** The aircraft drawn nearest to a screen point, or null. */
  pick(point) {
    if (!this.matrix || !this.map) return null;
    const { clientWidth, clientHeight } = this.map.getCanvas();
    let best = null;
    let nearest = PICK_PX;
    for (const item of this.placed) {
      const screen = projectToScreen(this.matrix, item.at, clientWidth, clientHeight);
      const distance = screen ? Math.hypot(screen.x - point.x, screen.y - point.y) : Infinity;
      if (distance < nearest) {
        nearest = distance;
        best = item.hex;
      }
    }
    return best;
  }
}
