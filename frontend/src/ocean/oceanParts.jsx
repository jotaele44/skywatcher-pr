import React from "react";

// Small pieces shared by the live and history panels of OceanWatcher.
export const utc = (value) => (value ? `${value.slice(0, 10)} ${value.slice(11, 16)} UTC` : "—");

export function Rows({ rows }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
      {rows.map(([label, value]) => (
        <React.Fragment key={label}>
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="break-words text-right text-foreground">{value ?? "—"}</dd>
        </React.Fragment>
      ))}
    </dl>
  );
}

// The credit lines are plain text from the source, with the link in brackets.
export function Credits({ lines }) {
  return (
    <ul className="space-y-1">
      {lines.map((line) => {
        const link = /^(.*?)\s*\((https:\/\/[^\s)]+)\)(.*)$/.exec(line);
        return (
          <li key={line}>
            {link ? <><a className="underline hover:text-primary" href={link[2]} target="_blank" rel="noreferrer">{link[1]}</a>{link[3]}</> : line}
          </li>
        );
      })}
    </ul>
  );
}
