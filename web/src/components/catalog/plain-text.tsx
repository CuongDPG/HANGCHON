import { Fragment, type ReactNode } from "react";

/**
 * Hiển thị mô tả dạng markdown đơn giản (đoạn văn, gạch đầu dòng, **đậm**) mà không cần thư viện,
 * và không chèn HTML thô (an toàn với nội dung AI viết). Trong một khối, dòng thường và dòng gạch đầu dòng
 * tách thành đoạn + danh sách riêng (vd «**Điều mình chưa ưng:**» rồi các ý) để dòng dài xuống hàng thụt đúng.
 */
function inline(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((p, i) =>
    p.startsWith("**") && p.endsWith("**") ? <strong key={i}>{p.slice(2, -2)}</strong> : <Fragment key={i}>{p}</Fragment>,
  );
}

const BULLET = /^[-*•]\s+/;

export function PlainText({ text, className }: { text: string; className?: string }) {
  const out: ReactNode[] = [];
  text
    .trim()
    .split(/\n\s*\n/)
    .forEach((block, i) => {
      const lines = block.split("\n").map((l) => l.trim()).filter(Boolean);
      // gom các dòng liền nhau cùng loại (gạch đầu dòng / thường)
      const runs: { list: boolean; lines: string[] }[] = [];
      for (const l of lines) {
        const list = BULLET.test(l);
        const last = runs[runs.length - 1];
        if (last && last.list === list) last.lines.push(l);
        else runs.push({ list, lines: [l] });
      }
      runs.forEach((r, j) => {
        const key = `${i}-${j}`;
        if (r.list) {
          out.push(
            <ul key={key} className="my-2 list-disc space-y-1 pl-5">
              {r.lines.map((l, k) => (
                <li key={k}>{inline(l.replace(BULLET, ""))}</li>
              ))}
            </ul>,
          );
        } else {
          out.push(
            <p key={key} className="my-2">
              {r.lines.map((l, k) => (
                <Fragment key={k}>
                  {k > 0 ? <br /> : null}
                  {inline(l)}
                </Fragment>
              ))}
            </p>,
          );
        }
      });
    });
  return <div className={`[&>:first-child]:mt-0 [&>:last-child]:mb-0 ${className ?? ""}`}>{out}</div>;
}
