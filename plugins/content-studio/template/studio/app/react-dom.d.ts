// The repo has no @types/react-dom (Remotion renders the reels itself); the studio only needs this.
declare module "react-dom/client" {
  import type { ReactNode } from "react";
  export function createRoot(container: Element): { render(node: ReactNode): void };
}
