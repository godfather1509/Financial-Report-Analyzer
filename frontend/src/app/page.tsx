import { PdfWorkspace } from "@/components/PdfWorkspace";

export default function Home() {
  return (
    <main className="flex min-h-screen flex-col bg-slate-50 font-sans text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <PdfWorkspace />
    </main>
  );
}
