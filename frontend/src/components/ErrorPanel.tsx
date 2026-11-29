import { useEffect, useRef } from "react";
import { vi } from "../i18n/vi";

export interface ShownError {
  code: string;
  message: string;
  retryAfterS: number | null;
}

/** Error screen: always a title and a sentence, never an empty box. Cap errors (429) show when
 * the next try is possible. */
export function ErrorPanel({ error }: { error: ShownError }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), [error]);
  const title = vi.errors.titles[error.code] ?? vi.errors.generic;
  const message = error.message || vi.errors.unknown;
  let retry = "";
  if (error.retryAfterS !== null) {
    const minutes = Math.ceil(error.retryAfterS / 60);
    retry = vi.errors.retryIn(Math.floor(minutes / 60), minutes % 60);
  }
  return (
    <section className="status tone-neutral" aria-labelledby="error-title">
      <h1 id="error-title" ref={heading} tabIndex={-1}>
        {title}
      </h1>
      <p>{message}</p>
      {retry ? <p className="small">{retry}</p> : null}
    </section>
  );
}
