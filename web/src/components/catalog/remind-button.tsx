"use client";

import { BellRing, Check } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { Sheet } from "@/components/ui/overlay";
import { notifyError } from "@/components/ui/toast";
import { catalogApi } from "@/lib/api/catalog";

type RemindProps = {
  slug: string;
  title: string;
  /** "product" = «Báo mình khi có hàng» ở trang sản phẩm (món hết hàng); mặc định là đợt sắp mở. */
  kind?: "drop" | "product";
  block?: boolean;
};

/**
 * «Nhắc mình» ở đợt sắp mở / «Báo mình khi có hàng» ở món đang hết: lưu số điện thoại / Zalo, có hàng (hoặc đợt
 * mở) thì mình nhắn đúng một tin.
 */
export function RemindButton({ slug, title, kind = "drop", block }: RemindProps) {
  const product = kind === "product";
  const formId = `remind-${useId()}`; // trang sản phẩm có hai khối mua (điện thoại / máy tính): id form phải riêng
  const [open, setOpen] = useState(false);
  const [contact, setContact] = useState("");
  const [saving, setSaving] = useState(false);
  const [done, setDone] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      await (product ? catalogApi.remindProduct : catalogApi.remind)(slug, contact.trim());
      setDone(true);
      setOpen(false);
    } catch (err) {
      notifyError(err);
    } finally {
      setSaving(false);
    }
  }

  if (done) {
    return (
      <span className="inline-flex items-center gap-1 text-[14px] font-medium text-auto">
        <Check className="size-4" aria-hidden /> {product ? "Có hàng mình sẽ nhắn bạn" : "Sẽ nhắc bạn"}
      </span>
    );
  }
  return (
    <>
      <Button
        variant="secondary"
        size={product ? "md" : "sm"}
        block={block}
        icon={<BellRing className="size-4" />}
        onClick={() => setOpen(true)}
      >
        {product ? "Báo mình khi có hàng" : "Nhắc mình"}
      </Button>
      <Sheet
        open={open}
        onClose={() => setOpen(false)}
        title={product ? "Báo mình khi có hàng" : "Nhắc mình khi đợt mở"}
        footer={
          <Button type="submit" form={formId} block loading={saving} disabled={contact.trim().length < 6}>
            {product ? "Báo mình" : "Nhắc mình"}
          </Button>
        }
      >
        <form id={formId} onSubmit={submit} className="flex flex-col gap-3">
          <p className="text-[15px] text-ink-2">
            {product
              ? `«${title}» có hàng lại là mình nhắn bạn đúng một tin. Không nhắn quảng cáo khác.`
              : `«${title}» mở là mình nhắn bạn đúng một tin. Không nhắn quảng cáo khác.`}
          </p>
          <Input
            label="Số điện thoại hoặc Zalo"
            value={contact}
            onChange={(e) => setContact(e.target.value)}
            inputMode="tel"
            autoComplete="tel"
            required
            maxLength={200}
          />
        </form>
      </Sheet>
    </>
  );
}
