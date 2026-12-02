"use client";

// The in-app help (P105-S25, ADR 0286 Decision 5): rendered from
// docs/help/<app>.md into help.generated.ts by tools/a11y-check/generate.mjs,
// which escapes everything and only lets its own small set of tags through.
// The same source is the tagged help PDF (`/hilfe.pdf`).

import { HELP, type HelpAppId } from "./help.generated";

export type { HelpAppId };

export function HelpContent({ app }: { app: HelpAppId }) {
  return (
    <article lang="de" className="a11y-help">
      <div dangerouslySetInnerHTML={{ __html: HELP[app].html }} />
      <p>
        <a href="/hilfe.pdf">Diese Hilfe als barrierefreies PDF</a>
      </p>
    </article>
  );
}

export function helpTitle(app: HelpAppId): string {
  return HELP[app].title;
}
