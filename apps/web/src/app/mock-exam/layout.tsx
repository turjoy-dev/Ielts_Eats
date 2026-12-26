import type { Metadata } from "next";

export const metadata: Metadata = { title: "Full mock tests" };

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
