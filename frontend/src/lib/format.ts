export const MAX_PDF_SIZE_BYTES = 25 * 1024 * 1024; // 25 MB

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  return `${value.toFixed(value >= 10 ? 1 : 2)} ${units[unitIndex]}`;
}

export function formatTimestamp(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function validatePdfFile(file: File): string | null {
  const isPdfType =
    file.type === "application/pdf" ||
    file.name.toLowerCase().endsWith(".pdf");

  if (!isPdfType) {
    return "Only PDF files (.pdf) are supported.";
  }

  if (file.size === 0) {
    return "The selected PDF file is empty.";
  }

  if (file.size > MAX_PDF_SIZE_BYTES) {
    return `File size (${formatBytes(file.size)}) exceeds the ${formatBytes(MAX_PDF_SIZE_BYTES)} limit.`;
  }

  return null;
}
