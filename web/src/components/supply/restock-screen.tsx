"use client";

import { Plus, Trash2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Button, Card, CardHeader, EmptyState, IconButton, Input, InlineSelect, PageHeader, SkeletonList, Textarea, notifySuccess } from "@/components/ui";
import { QuantityStepper } from "@/components/orders/quantity-stepper";
import {
  fetchRestockSuggestion,
  restockKey,
  useCreateRestockOrder,
  useRestockOptions,
  useRestockSuggestion,
  useSuppliers,
  type RestockSuggestion,
} from "@/lib/api/supply";
import { moneyAmount } from "./shared";

const BACK = "/desk/nhap-hang?tab=don";
const CURRENCIES = ["CNY", "JPY", "VND"];

type Line = { key: number; pick: string | null; description: string; source_url: string | null; quantity: number; price: string; basis: string | null };

function lineFrom(s: RestockSuggestion, key = Date.now()): Line {
  return {
    key,
    pick: restockKey(s.product_id, s.variant_id),
    description: s.description,
    source_url: s.source_url,
    quantity: s.suggested_qty,
    price: String(Number(s.unit_price_amount)),
    basis: s.qty_basis,
  };
}

function priceNum(v: string) {
  const n = Number(v.replace(",", ".").replace(/[^\d.]/g, ""));
  return Number.isFinite(n) ? n : 0;
}

/** Đơn nhập bù hàng giữ sẵn (g8, bán liên tục). `?product=&variant=` (nút «Đặt thêm» ở tab Tồn) điền sẵn NCC, số lượng gợi ý, giá lần trước. */
export function RestockScreen() {
  const params = useSearchParams();
  const product = params.get("product");
  const variant = params.get("variant") || null;
  const sug = useRestockSuggestion(product, variant);
  if (product && sug.isPending)
    return (
      <div className="flex flex-col gap-4">
        <PageHeader loading backHref={BACK} />
        <SkeletonList rows={3} />
      </div>
    );
  if (product && sug.isError)
    return (
      <div className="flex flex-col gap-4">
        <PageHeader title="Đặt thêm hàng" backHref={BACK} />
        <EmptyState tone="error" title="Chưa mở được món" description={sug.error.message} />
      </div>
    );
  return <RestockForm initial={sug.data ?? null} />;
}

function RestockForm({ initial }: { initial: RestockSuggestion | null }) {
  const router = useRouter();
  const options = useRestockOptions();
  const suppliers = useSuppliers();
  const create = useCreateRestockOrder();
  const [lines, setLines] = useState<Line[]>(() => [initial ? lineFrom(initial, 1) : { key: 1, pick: null, description: "", source_url: null, quantity: 1, price: "", basis: null }]);
  const [supplierId, setSupplierId] = useState<string | null>(initial?.supplier_id ?? null);
  const [currency, setCurrency] = useState(initial?.currency ?? "CNY");
  const [notes, setNotes] = useState("");
  const [loadingKey, setLoadingKey] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const opts = (options.data ?? []).map((o) => ({
    value: restockKey(o.product_id, o.variant_id),
    label: o.name,
    hint: o.available === null ? "chưa có tồn" : `còn ${o.available}${o.low ? " · sắp hết" : ""}`,
  }));
  const supplierOpts = (suppliers.data?.items ?? []).filter((s) => !s.is_blocked).map((s) => ({ value: s.id, label: s.name }));
  const update = (key: number, patch: Partial<Line>) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)));

  async function pick(key: number, value: string) {
    update(key, { pick: value });
    const [pid, vid] = value.split("|");
    setLoadingKey(key);
    try {
      const s = await fetchRestockSuggestion(pid, vid || null);
      setLines((ls) => ls.map((l) => (l.key === key ? lineFrom(s, key) : l)));
      if (!supplierId && s.supplier_id) {
        setSupplierId(s.supplier_id);
        setCurrency(s.currency);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Chưa lấy được gợi ý cho món này.");
    } finally {
      setLoadingKey(null);
    }
  }

  const ready = lines.filter((l) => l.pick && l.description.trim() && l.quantity > 0);
  const total = ready.reduce((a, l) => a + priceNum(l.price) * l.quantity, 0);

  async function submit() {
    setError(null);
    try {
      const po = await create.mutateAsync({
        supplier_id: supplierId,
        currency,
        notes: notes.trim() || null,
        lines: ready.map((l) => {
          const [product_id, variant_id] = l.pick!.split("|");
          return { product_id, variant_id: variant_id || null, description: l.description.trim(), source_url: l.source_url, quantity: l.quantity, unit_price_amount: String(priceNum(l.price)) };
        }),
      });
      notifySuccess(`Đã soạn đơn nhập bù ${po.code}, chờ chị duyệt đặt hàng`);
      router.push(`/desk/nhap-hang/don/${po.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Chưa tạo được đơn nhập bù.");
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Đặt thêm hàng" backHref={BACK} description="Đơn nhập bù cho hàng giữ sẵn. Hàng về thì tự cộng vào tồn kho; đặt hàng luôn chờ chị duyệt." />
      <Card className="flex flex-col gap-3">
        <CardHeader title="Món" />
        {options.isError ? <p className="text-[14px] text-seal">{options.error.message}</p> : null}
        {lines.map((l) => (
          <div key={l.key} className="flex flex-col gap-2 rounded-md border border-line p-3">
            <div className="flex items-start gap-2">
              <InlineSelect
                className="min-w-0 flex-1"
                aria-label="Món"
                value={l.pick}
                placeholder={options.isPending ? "Đang tải…" : "Chọn món"}
                disabled={options.isPending}
                onChange={(v) => pick(l.key, v)}
                options={opts}
              />
              {lines.length > 1 ? <IconButton label="Bỏ dòng này" icon={<Trash2 />} onClick={() => setLines(lines.filter((x) => x.key !== l.key))} /> : null}
            </div>
            {l.pick ? (
              <>
                <Input aria-label="Mô tả gửi bên bán" label="Mô tả gửi bên bán" value={l.description} onChange={(e) => update(l.key, { description: e.target.value })} />
                <div className="flex items-center gap-2">
                  <QuantityStepper className="shrink-0" value={l.quantity} max={999} onChange={(q) => update(l.key, { quantity: q })} />
                  <Input wrapperClassName="min-w-0 flex-1 md:w-48 md:flex-none" aria-label="Giá mỗi cái" placeholder="Giá mỗi cái" inputMode="decimal" trailing={currency} value={l.price} onChange={(e) => update(l.key, { price: e.target.value })} />
                </div>
                {loadingKey === l.key ? <p className="text-[13px] text-ink-2">Đang lấy gợi ý…</p> : l.basis ? <p className="text-[13px] text-ink-2">Gợi ý: {l.basis}</p> : null}
              </>
            ) : null}
          </div>
        ))}
        <Button variant="secondary" size="sm" icon={<Plus className="size-4" />} className="self-start" onClick={() => setLines([...lines, { key: Date.now(), pick: null, description: "", source_url: null, quantity: 1, price: "", basis: null }])}>
          Thêm món
        </Button>
      </Card>
      <Card className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <InlineSelect
          label="Nhà cung cấp"
          hint={initial?.supplier_basis ?? undefined}
          value={supplierId}
          placeholder={suppliers.isPending ? "Đang tải…" : supplierOpts.length ? "Chọn nhà cung cấp" : "Chưa có nhà cung cấp"}
          disabled={!supplierOpts.length}
          onChange={setSupplierId}
          options={supplierOpts}
        />
        <InlineSelect label="Tiền tệ" value={currency} onChange={setCurrency} options={CURRENCIES.map((c) => ({ value: c, label: c }))} />
        <Textarea label="Ghi chú" rows={2} wrapperClassName="md:col-span-2" placeholder="vd Giữ sẵn cho tháng tới" value={notes} onChange={(e) => setNotes(e.target.value)} />
      </Card>
      {error ? <p role="alert" className="rounded-md bg-seal-wash px-3 py-2.5 text-[14px] text-seal">{error}</p> : null}
      <div className="flex flex-col gap-2 md:flex-row md:items-center md:justify-end md:gap-4">
        <p className="text-[14px]">
          Tiền hàng: <b>{moneyAmount(total, currency)}</b> · {ready.reduce((a, l) => a + l.quantity, 0)} cái
        </p>
        <Button size="lg" loading={create.isPending} disabled={!ready.length || loadingKey !== null} onClick={submit}>
          Soạn đơn, gửi chị duyệt
        </Button>
      </div>
    </div>
  );
}
