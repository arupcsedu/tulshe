// This test uses only these two Node APIs. The web package deliberately does
// not install all Node type declarations. Runtime execution is actual Node22.
declare module 'node:fs' {
  export function writeFileSync(path: string, data: string): void;
}
declare const process: {env: Record<string, string | undefined>};
