"use client";

import { createContext, useContext } from "react";

/** Zugangspasswort für alle kostenpflichtigen Backend-Aufrufe (Optimierung, Vorschläge). */
export const AccessContext = createContext<string>("");

export function useAccessPassword(): string {
  return useContext(AccessContext);
}
