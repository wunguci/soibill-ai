// Client-side check before upload: format from the leading bytes, size 1 to 10,485,760 bytes.
// The server checks again; this only avoids an upload that would be rejected.
export const MAX_IMAGE_BYTES = 10_485_760;

export type ImageKind = "image/png" | "image/jpeg";

export function sniffImage(head: Uint8Array): ImageKind | null {
  const png = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
  if (head.length >= 8 && png.every((b, i) => head[i] === b)) return "image/png";
  if (head.length >= 3 && head[0] === 0xff && head[1] === 0xd8 && head[2] === 0xff) return "image/jpeg";
  return null;
}

export type ImageCheck = { ok: true; kind: ImageKind } | { ok: false; reason: "format" | "size" };

export function checkImage(size: number, head: Uint8Array): ImageCheck {
  if (size < 1 || size > MAX_IMAGE_BYTES) return { ok: false, reason: "size" };
  const kind = sniffImage(head);
  return kind ? { ok: true, kind } : { ok: false, reason: "format" };
}

export async function checkFile(file: Blob): Promise<ImageCheck> {
  const head = new Uint8Array(await file.slice(0, 8).arrayBuffer());
  return checkImage(file.size, head);
}
