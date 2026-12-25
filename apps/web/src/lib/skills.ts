import { BookOpen, Headphones, Mic, PenTool, type LucideIcon } from "lucide-react";

export type SkillKey = "listening" | "reading" | "writing" | "speaking";

export interface Skill {
  key: SkillKey;
  name: string;
  href: string;
  icon: LucideIcon;
  /** What the learner does on this page, in one line. */
  summary: string;
  /** Short verb phrase for buttons. */
  action: string;
  /** Enamel colour defined in globals.css. */
  color: string;
}

/** Exam order: this is also the order of the tiffin tiers, top to bottom. */
export const SKILLS: Skill[] = [
  {
    key: "listening",
    name: "Listening",
    href: "/listening",
    icon: Headphones,
    summary: "40 questions, 30 minutes",
    action: "Start a listening test",
    color: "var(--skill-listening)",
  },
  {
    key: "reading",
    name: "Reading",
    href: "/reading",
    icon: BookOpen,
    summary: "40 questions, 60 minutes",
    action: "Start a reading test",
    color: "var(--skill-reading)",
  },
  {
    key: "writing",
    name: "Writing",
    href: "/writing",
    icon: PenTool,
    summary: "A report and an essay",
    action: "Start a writing test",
    color: "var(--skill-writing)",
  },
  {
    key: "speaking",
    name: "Speaking",
    href: "/speaking",
    icon: Mic,
    summary: "Three spoken parts",
    action: "Start a speaking test",
    color: "var(--skill-speaking)",
  },
];

export const SKILL_BY_KEY = Object.fromEntries(SKILLS.map((s) => [s.key, s])) as Record<SkillKey, Skill>;
