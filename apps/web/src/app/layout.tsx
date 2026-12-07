import type { Metadata } from "next";
import "./globals.css";
import { AppShell } from "@/components/AppShell";

export const metadata: Metadata = {
  title: "IELTS Eats — Free AI IELTS Preparation Studio",
  description:
    "100% free IELTS Speaking, Writing, Reading, Listening, and Band 8-9 Vocabulary studio powered by Gemini, Groq, OpenRouter, or Local Ollama.",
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
