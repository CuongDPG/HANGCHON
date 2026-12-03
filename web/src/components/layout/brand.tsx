import { cn } from "@/lib/cn";

/**
 * Logo chữ «HÀNG CHỌN»: chữ O là vòng tích xanh ngọc, dấu nặng nằm dưới. `sub` là dòng phụ (vd. "Bàn làm việc").
 * Trình đọc màn hình đọc «Hàng Chọn»; phần chữ + hình bên trong chỉ để nhìn.
 */
export function Brand({ sub, className }: { sub?: string; className?: string }) {
  return (
    <span className={cn("inline-flex flex-col leading-none", className)}>
      <span role="img" aria-label="Hàng Chọn" className="inline-flex items-baseline font-display text-[18px] font-extrabold tracking-[0.02em] whitespace-nowrap">
        <span aria-hidden>HÀNG</span>
        <span aria-hidden className="w-[0.26em]" />
        <span aria-hidden>CH</span>
        <span aria-hidden className="relative mx-[0.05em] inline-flex text-brand">
          <svg viewBox="0 0 32 32" className="size-[0.8em] translate-y-[0.04em]" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="16" cy="16" r="13.4" strokeWidth="5" />
            <path d="M10.2 16.5l4.1 4.1 7.6-7.9" strokeWidth="4.3" />
          </svg>
          <span className="absolute top-[calc(100%+0.13em)] left-1/2 size-[0.135em] -translate-x-1/2 rounded-full bg-brand" />
        </span>
        <span aria-hidden>N</span>
      </span>
      {sub ? <span className="mt-[9px] text-[11.5px] font-medium tracking-[0.04em] text-ink-2">{sub}</span> : null}
    </span>
  );
}

/** Dấu nhận diện đứng riêng (tab trình duyệt, biểu tượng ứng dụng): vòng tròn xanh ngọc, dấu tích ở giữa. */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cn("shrink-0 text-brand", className)} aria-hidden>
      <g transform="rotate(-8 16 16)" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="16" cy="16" r="13.6" strokeWidth="2.8" />
        <path d="M9.6 16.5l4.4 4.4 8.6-8.9" strokeWidth="3" />
      </g>
    </svg>
  );
}
