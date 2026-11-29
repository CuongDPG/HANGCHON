"use client";

import { Button, EmptyState, Input, SkeletonList, notifySuccess } from "@/components/ui";
import { SettingsHeader } from "@/components/control/settings-nav";
import { useSelectionSettings, useUpdateSelectionSettings } from "@/lib/api/selection";
import { SELECTION_SETTINGS_AREA } from "@/lib/desk-sections";

/** Bàn chọn → Cài đặt → «Bàn chọn»: số ngày thử mỗi món (thanh «ngày thử thứ n/14» trên thẻ). */
export function SelectionSettingsScreen() {
  const settings = useSelectionSettings();
  const save = useUpdateSelectionSettings();
  return (
    <div className="flex flex-col gap-4">
      <SettingsHeader area={SELECTION_SETTINGS_AREA} />
      {settings.isPending ? (
        <SkeletonList rows={1} />
      ) : settings.error ? (
        <EmptyState tone="error" title="Chưa tải được" description={settings.error.message} />
      ) : (
        <form
          className="flex max-w-prose flex-col gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            const v = Number(new FormData(e.currentTarget).get("trial_days"));
            await save.mutateAsync({ trial_days: v });
            notifySuccess("Đã lưu số ngày thử");
          }}
        >
          <Input
            name="trial_days"
            type="number"
            min={1}
            max={90}
            label="Số ngày thử mỗi món"
            hint="Thanh tiến độ «ngày thử thứ n/14» trên thẻ."
            defaultValue={settings.data.trial_days}
            trailing="ngày"
          />
          <Button type="submit" loading={save.isPending} className="self-start">
            Lưu
          </Button>
        </form>
      )}
    </div>
  );
}
