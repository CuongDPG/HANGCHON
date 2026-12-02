"use client";

import { CalendarClock, Hourglass, ShoppingBag } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { RemindButton } from "@/components/catalog/remind-button";
import { Badge, Button, Chip, Money, Segmented, notifySuccess } from "@/components/ui";
import type { ProductDetail } from "@/lib/api/catalog";
import { addToCart } from "@/lib/cart";
import { cn } from "@/lib/cn";
import { formatDayMonth } from "@/lib/format";
import { QuantityStepper } from "./quantity-stepper";

/** Trần mỗi dòng đặt trước — khớp `PREORDER_MAX_QTY` của API. */
const PREORDER_MAX = 10;

export type BuyMode = "stock" | "drop" | "preorder";

export type BuyBoxProps = {
  product: ProductDetail;
  /** false = bỏ dòng giá + trạng thái (trang đã hiện giá ngay dưới tên món, vd. máy tính). */
  showSummary?: boolean;
};

/**
 * Khối mua trên trang sản phẩm (bán liên tục): chọn phân loại, chọn cách mua — «Giao ngay từ kho» (có sẵn),
 * «Mua theo đợt» (đợt đang mở) hoặc «Đặt trước» (hết hàng, giao trong khoảng N ngày); hết hẳn thì «Báo mình khi có
 * hàng». Giỏ lưu ở trình duyệt; trang đặt hàng hỏi lại máy chủ giá và suất/tồn thật.
 */
export function BuyBox({ product: p, showSummary = true }: BuyBoxProps) {
  const router = useRouter();
  const [qty, setQty] = useState(1);
  const variants = p.variants ?? [];
  const [variantId, setVariantId] = useState<string | undefined>(() => (variants.find((x) => x.stock > 0) ?? variants[0])?.id);
  const v = variants.find((x) => x.id === variantId);

  const stock = v ? v.stock : p.stock;
  const drop = p.drop && (p.drop.slots_left === null || p.drop.slots_left > 0) && (!v || v.in_drop) ? p.drop : null;
  const modes: BuyMode[] = [];
  if (stock > 0) modes.push("stock");
  if (drop) modes.push("drop");
  if (!modes.length && p.preorder_lead_days) modes.push("preorder");
  const [picked, setPicked] = useState<BuyMode | null>(null);
  const mode: BuyMode | null = picked && modes.includes(picked) ? picked : (modes[0] ?? null);

  const listPrice = v?.price_vnd ?? p.list_price_vnd;
  const price = mode === "drop" && drop ? drop.price_vnd : listPrice;
  const max = mode === "stock" ? stock : mode === "drop" && drop ? Math.min(drop.slots_left ?? 99, drop.max_per_order ?? 99) : PREORDER_MAX;
  const safeMax = Math.max(1, Math.min(99, max));
  const count = Math.min(qty, safeMax);

  function add() {
    addToCart(
      {
        productId: p.id,
        slug: p.slug,
        name: p.name,
        priceVnd: price,
        imageUrl: p.image?.src_small ?? undefined,
        variantId: v?.id,
        variantName: v?.name,
        dropId: mode === "drop" ? drop?.id : undefined,
        dropLabel: mode === "drop" ? drop?.label : undefined,
        preorder: mode === "preorder" || undefined,
        preorderDays: mode === "preorder" ? (p.preorder_lead_days ?? undefined) : undefined,
      },
      count,
    );
  }

  return (
    <section aria-label="Đặt mua" className="flex flex-col gap-3 rounded-md border border-line bg-surface p-4">
      <div className={cn("flex items-baseline justify-between gap-3", !showSummary && "hidden")}>
        <span className="flex items-baseline gap-2">
          <Money value={price} className="font-display text-[24px] font-extrabold" />
          {mode === "drop" && listPrice > price ? <Money value={listPrice} strike className="text-[15px]" /> : null}
        </span>
        <ModeBadge mode={mode} dropLabel={drop?.label} />
      </div>

      {variants.length ? (
        <div role="group" aria-label="Phân loại" className="flex flex-wrap gap-2">
          {variants.map((x) => (
            <Chip key={x.id} selected={x.id === variantId} onClick={() => setVariantId(x.id)}>
              {x.name}
            </Chip>
          ))}
        </div>
      ) : null}

      {modes.length > 1 ? (
        <Segmented
          aria-label="Cách mua"
          block
          value={mode ?? "stock"}
          onChange={(m) => setPicked(m)}
          options={[
            { value: "stock", label: "Giao ngay từ kho" },
            { value: "drop", label: "Mua theo đợt" },
          ]}
        />
      ) : null}

      <ModeNote mode={mode} stock={stock} drop={drop} leadDays={p.preorder_lead_days} />

      {mode === null ? (
        <RemindButton slug={p.slug} title={p.name} kind="product" block />
      ) : (
        <>
          <div className="flex items-center justify-between gap-3">
            <span className="text-[15px] text-ink-2">Số lượng</span>
            <QuantityStepper value={count} onChange={setQty} max={safeMax} />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <Button
              variant="secondary"
              icon={<ShoppingBag className="size-4" />}
              onClick={() => {
                add();
                notifySuccess(`Đã thêm ${count} ${p.name} vào giỏ`);
              }}
            >
              Thêm vào giỏ
            </Button>
            <Button
              onClick={() => {
                add();
                router.push(mode === "drop" && drop ? `/dat-hang?dot=${encodeURIComponent(drop.id)}` : "/dat-hang");
              }}
            >
              {mode === "drop" ? "Đặt mua chung" : mode === "preorder" ? "Đặt trước" : "Đặt ngay"}
            </Button>
          </div>
        </>
      )}
    </section>
  );
}

/** Nhãn cách mua: «Có sẵn» · «Mua chung · Đợt 12» · «Đặt trước» · «Hết hàng». */
export function ModeBadge({ mode, dropLabel }: { mode: BuyMode | null; dropLabel?: string }) {
  if (mode === "stock") return <Badge tone="success">Có sẵn</Badge>;
  if (mode === "drop")
    return (
      <Badge tone="accent" icon={<Hourglass />}>
        {dropLabel ? `Mua chung · ${dropLabel}` : "Mua chung"}
      </Badge>
    );
  if (mode === "preorder")
    return (
      <Badge tone="warning" icon={<CalendarClock />}>
        Đặt trước
      </Badge>
    );
  return <Badge tone="outline">Hết hàng</Badge>;
}

function ModeNote({ mode, stock, drop, leadDays }: { mode: BuyMode | null; stock: number; drop: ProductDetail["drop"]; leadDays: number | null }) {
  let text: string;
  if (mode === "stock") text = `Còn ${stock} cái, mình gửi trong 1–2 ngày.`;
  else if (mode === "drop" && drop)
    text =
      [drop.slots_left !== null ? `Còn ${drop.slots_left} suất` : null, drop.expected_arrival_date ? `hàng về dự kiến ${formatDayMonth(drop.expected_arrival_date)}` : null]
        .filter(Boolean)
        .join(", ") || drop.label;
  else if (mode === "preorder") text = `Giao trong khoảng ${leadDays} ngày kể từ khi bạn chuyển khoản.`;
  else text = "Món này đang hết. Bạn để lại số, có hàng mình nhắn.";
  const left = mode === "stock" ? stock : mode === "drop" ? (drop?.slots_left ?? null) : null;
  return <p className={cn("text-[14px] [text-wrap:pretty]", left !== null && left <= 5 ? "font-semibold text-seal" : "text-ink-2")}>{text}</p>;
}
