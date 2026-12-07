import type { ReactNode } from "react";
import { Orbit } from "./orbit";

export function EvaluationBackground() {
  return <div className="orbital-waves evaluation-waves" aria-hidden="true"><span /><span /></div>;
}

export function EvaluationHeading({ children, description }: { children: ReactNode; description: string }) {
  return <header className="evaluation-heading"><h1>{children}</h1><p>{description}</p></header>;
}

export function EvaluationOrbit() {
  return <div className="evaluation-orbit" aria-hidden="true"><Orbit /></div>;
}
