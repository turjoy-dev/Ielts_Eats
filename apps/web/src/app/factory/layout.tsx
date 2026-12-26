import type { Metadata } from "next";

export const metadata: Metadata = { title: "Test factory" };

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
