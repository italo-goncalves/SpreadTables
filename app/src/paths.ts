// Paths as the kernel sends them: forward slashes on every system, so Windows paths look
// like "C:/Users/ana/board.stb" and POSIX ones like "/home/ana/board.stb".

const DRIVE = /^[A-Za-z]:(\/|$)/;

export function isAbsolute(p: string) {
  return p.startsWith("/") || p.startsWith("~") || DRIVE.test(p) || p.startsWith("\\\\");
}

export function basename(p: string) {
  const parts = p.split(/[\\/]/).filter(Boolean);
  return parts[parts.length - 1] ?? p;
}

/** The folder holding `p` ("/" or "C:/" at the top). */
export function dirname(p: string) {
  const i = Math.max(p.lastIndexOf("/"), p.lastIndexOf("\\"));
  if (i < 0) return p;
  const d = p.slice(0, i);
  if (d === "") return "/";
  return /^[A-Za-z]:$/.test(d) ? d + "/" : d;
}

export function join(dir: string, name: string) {
  return dir.endsWith("/") || dir.endsWith("\\") ? dir + name : `${dir}/${name}`;
}

/** Breadcrumbs from the root ("/" or the drive) to `p`. */
export function crumbs(p: string): { label: string; path: string }[] {
  const drive = p.match(/^([A-Za-z]:)/)?.[1];
  const rest = drive ? p.slice(2) : p;
  const parts = rest.split("/").filter(Boolean);
  const root = drive ? `${drive}/` : "/";
  return [{ label: drive ?? "/", path: root }, ...parts.map((x, i) => ({ label: x, path: root + parts.slice(0, i + 1).join("/") }))];
}
