# PDF Prompt Studio (Frontend)

A Next.js App Router frontend for uploading a PDF document, writing a prompt, and displaying generated output. Backend routes are intentionally not implemented yet; all API client functions live in [`src/lib/api.ts`](src/lib/api.ts).

## Getting Started

```bash
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) in your browser.

## Environment Configuration

Copy `.env.example` to `.env.local` if your backend runs on a separate origin/port:

```env
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

When `NEXT_PUBLIC_API_BASE_URL` is omitted or empty, requests are sent to relative `/api/...` paths.

## Expected Backend API Contract

Defined in [`src/lib/api.ts`](src/lib/api.ts) and [`src/types/pdf.ts`](src/types/pdf.ts):

- `GET /api/health` → `{ status: "ok" | "degraded" | "down", version?, timestamp? }`
- `POST /api/pdf/upload` (`multipart/form-data` with `file`) → `{ documentId, fileName, fileSize, mimeType, pageCount?, uploadedAt }`
- `POST /api/pdf/prompt` (`application/json` with `{ documentId, prompt, model?, temperature? }`) → `{ output, documentId, model?, tokensUsed?, processingTimeMs?, citations?, createdAt }`
- `POST /api/pdf/analyze` (`multipart/form-data` with `file` and `prompt`) → same `PromptResponse` shape (used automatically if upload has not returned a `documentId`)
- `DELETE /api/pdf/:documentId` → deletes an uploaded PDF
