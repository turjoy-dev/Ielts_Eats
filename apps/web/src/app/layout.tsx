import type { Metadata } from "next";
import "./globals.css";
import { AppShell } from "@/components/AppShell";

export const metadata: Metadata = {
  title: { default: "IELTS Eats: free IELTS practice", template: "%s | IELTS Eats" },
  description:
    "Free practice tests for IELTS Listening, Reading, Writing and Speaking, with instant band scores and vocabulary in English and Bangla.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
