import type { Metadata } from "next";

export const metadata: Metadata = { title: "Vocabulary course" };

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
