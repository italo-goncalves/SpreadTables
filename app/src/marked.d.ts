// The parts of marked 4 used by text cards (the package ships no type declarations).
declare module "marked" {
  interface Renderer {
    html(html: string): string;
    link(href: string | null, title: string | null, text: string): string;
    image(href: string | null, title: string | null, text: string): string;
  }
  export const marked: {
    Renderer: new () => Renderer;
    parse(src: string, options?: Record<string, unknown>): string;
  };
}
