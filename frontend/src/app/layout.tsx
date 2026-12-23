import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Financial Report Analyzer",
  description:
    "Formal interface for uploading financial PDF reports, submitting analytical prompts, and reviewing structured output.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
