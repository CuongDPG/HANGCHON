# Hướng dẫn frontend (`web/`)

Đọc kèm [ARCHITECTURE.md](ARCHITECTURE.md) mục 8. Xem tận mắt mọi component: `http://localhost:3010/desk/kit`.

## 1. Nền tảng đã chọn

| Thứ | Bản | Ghi chú |
|---|---|---|
| Next.js | 16.4 (App Router, Turbopack) | `cacheComponents` + `partialPrefetching` bật (mặc định của bản 16.4) |
| React | 19.3 | `ref` là prop thường; `<Activity>` giữ trang đã rời |
| Tailwind CSS | 4.3 | Cấu hình trong `src/app/globals.css` (không có `tailwind.config`) |
| TypeScript | 5.9, `strict` | `bun run typecheck` = `next typegen && tsc --noEmit` |
| Dữ liệu | TanStack Query 5, zod 4, react-hook-form 7 | |
| Icon | lucide-react | luôn `aria-hidden` khi đi kèm chữ |
| Test | Vitest 5 (tiện ích), Playwright 1.62 (khói) | Playwright 1.62 dùng Chromium 1234 đã có sẵn trên máy |

Tài liệu Next.js đúng bản nằm ở `web/node_modules/next/dist/docs/` — **đọc ở đó**, bản 16.4 khác nhiều so với trí nhớ (xem `web/AGENTS.md`).

## 2. Thêm một màn hình

### Bàn làm việc (`/desk/...`)

1. Mọi khu đã có trong `src/lib/desk-nav.ts` và đã có trang giữ chỗ. **Không sửa `desk-nav.ts`** trừ khi thêm khu mới hẳn.
2. Thay nội dung `src/app/desk/(app)/<khu>/page.tsx`. Trang con thêm ở `src/app/desk/(app)/<khu>/<…>/page.tsx`
   (vd. `/desk/san-hang/[id]`). Nhóm `(app)` đã có khung (điều hướng, chặn đăng nhập, nút «Nói với AI», `error.tsx`).
3. Gọi API qua `src/lib/api/<module>.ts` (tên module như backend: `sourcing`, `selection`, `orders`…), trạng thái máy chủ dùng TanStack Query.
4. Component riêng của module đặt ở `src/components/<module>/`. Thứ dùng chung nhiều module → `src/components/ui/` (và bày thêm ở `/desk/kit`).

Trang desk là Client Component (dữ liệu sau đăng nhập, gọi từ trình duyệt):

```tsx
// src/app/desk/(app)/duyet/page.tsx
import { ApprovalsScreen } from "@/components/control/approvals-screen";
export const metadata = { title: "Chờ duyệt" };
export default function Page() {
  return <ApprovalsScreen />;
}
```

```tsx
// src/components/control/approvals-screen.tsx
"use client";
import { PageHeader, SkeletonList, EmptyState } from "@/components/ui";
import { useApprovals } from "@/lib/api/control";

export function ApprovalsScreen() {
  const { data, isPending, error } = useApprovals({ status: "pending" });
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Chờ duyệt" />
      {isPending ? <SkeletonList /> : error ? <EmptyState tone="error" title="Chưa tải được" description={error.message} /> : …}
    </div>
  );
}
```

### Website cho khách (`/...`)

1. Trang ở `src/app/(store)/<đường-dẫn>/page.tsx`, đã có trang giữ chỗ cho mọi route trong bản đồ (mục 6).
2. Mặc định là **Server Component**, lấy dữ liệu bằng `api.get(...)` (không cần cookie). Có dữ liệu sản phẩm thì kèm JSON-LD `Product`/`Offer` (e10).
3. Phần tương tác (giỏ, chọn số lượng, ô hỏi trợ lý) tách thành Client Component nhỏ.
4. Với `cacheComponents`: đọc `params`, `searchParams`, `cookies()` hoặc gọi API không cache là **dữ liệu theo request** → đặt trong
   `<Suspense fallback={…}>` (xem mẫu ở `src/app/(store)/san-pham/[slug]/page.tsx`) hoặc cache bằng `"use cache"`. Build sẽ báo lỗi nếu quên.
   Client Component dùng `usePathname`/`useSearchParams` ở route động cũng phải nằm trong `<Suspense>` (xem `store-nav-links.tsx`).

### Quy ước chung

- Mỗi trang đúng một `PageHeader` (một `<h1>`). Nút quay lại chỉ là mũi tên (`backHref`).
- Bàn làm việc: đầu trang là **một hàng cao cố định 44px** (khung `data-desk` tự thu `PageHeader`: tiêu đề 21/22px, không xuống dòng) để chuyển màn không nhảy;
  không viết câu hướng dẫn (`description`) — số đếm nằm ở tab/chip, chỉ giữ số liệu, trạng thái, cảnh báo. Trạng thái là `badge` cạnh tiêu đề (eyebrow không viết HOA).
  Thao tác trong `actions`: cao 36px (`Button`/`IconButton` `size="sm"`), nhãn 1–2 chữ, tối đa 1 nút chính + 2 nút khác; phần còn lại và liên kết sang màn liên quan
  vào menu «⋯» (`DeskMoreMenu`, `relatedItems()`). Trang cấu hình của khu: `settings={{ href, label }}` → một nút bánh răng cuối hàng tiêu đề; khu có từ hai trang cấu hình trở lên thì bánh răng nhãn «Cài đặt» mở tab đầu, các trang dùng `SettingsHeader area={…}` (tiêu đề «Cài đặt <khu>», mũi tên về khu, tab theo route).
  Điện thoại: nút có icon chỉ còn icon. Desk phủ hết bề ngang màn hình; chỉ form/đoạn đọc dài mới tự giới hạn bề rộng.
- **Ba tầng điều hướng của desk** (mỗi khu theo thứ tự công việc):
  1. *Tiêu đề là tab* — các mục lớn của khu, mỗi mục một trang/URL: `<PageHeader sections={PRODUCT_SECTIONS} active="drops" />` → `Sản phẩm | Đợt bán | …`
     (mục đang mở là h1, mục khác là liên kết mờ; tối đa 5; khai báo trong `src/lib/desk-sections.ts`). Hơn 5 mục (Cài đặt) → tiêu đề + tab tầng 2 theo route.
  2. *Tab* (`Tabs`, gạch chân) — bước/giai đoạn trong một mục, có số đếm. Bước là trang riêng → `TabLinks` (cùng kiểu).
  3. *Chip* — phân loại dữ liệu (nhóm, kênh, khoảng thời gian), cùng một hàng `Toolbar` với ô tìm/sắp xếp/chọn kỳ canh phải (`end`, `ToolbarSearch`).
  Lựa chọn tầng 2/3 luôn nằm trong URL (`useUrlParam`, `router.replace`) để quay lại/tải lại vẫn đúng chỗ.
- Trang chi tiết desk: mũi tên quay lại + tên + `badge` trạng thái trên hàng tiêu đề, phần của trang là tab tầng 2. Đang tải/lỗi vẫn dựng cùng khung
  (`<PageHeader loading backHref=… />`, fallback `<Suspense>` dùng `DeskPageFallback`) với **đúng mũi tên quay lại** như khi đã tải — không bao giờ mất đầu trang.
  `e2e/desk-layout.spec.ts` canh chiều cao 44px và việc nội dung không nhảy giữa các mục tầng 1.
- Trang gốc bọc nội dung trong `<div className="flex flex-col gap-4">` (desk luôn `gap-4`); khung đã lo lề và khoảng chừa cho thanh điều hướng.
- Website cho khách: thiết kế ở **390px trước**, rồi nới bằng `md:` (768px). Bàn làm việc: **máy tính trước** (1280/1440/1920, 1024 vẫn phải dùng được); điện thoại chỉ giữ thanh tab dưới như hiện có.
  `md:` cũng là mốc điều hướng chuyển từ thanh dưới sang hàng menu trên (`DeskTopBar`: logo trái; **mọi khu** của `desk-nav.ts` theo thứ tự chị xếp (mặc định thứ tự công việc) + ảnh đại diện là một cụm canh phải; 1280px đủ cả 11 khu, hẹp hơn thì các mục cuối tự dồn vào menu «⋯»; menu ảnh đại diện: Cài đặt, Bộ giao diện, Đăng xuất; sáng/tối chọn ở *Cài đặt → Tài khoản*).
- **Điện thoại: thanh dưới = 4 tiện ích ghim + ô «Tiện ích»** (kiểu PWA PMAI). «Tiện ích» mở `/desk/tien-ich`: mọi khu (icon, tên, mũi tên), ngôi sao ghim/bỏ ghim tối đa 4 (`MAX_NAV_PINS`), Cài đặt ở nhóm «Quản trị» cuối, cuối trang là tài khoản + Đăng xuất.
  Ghim lưu ở máy chủ **theo từng người** (`GET/PATCH /api/desk/auth/me/nav-pins`, dòng `app_settings` khoá `nav_pins.<user_id>`); chưa ghim bao giờ → mặc định Nhắc việc · Săn hàng · Bàn chọn · Nội dung (`DEFAULT_NAV_PINS`).
  **Thứ tự** các khu chị tự xếp (nút «Sắp xếp» → mũi tên lên/xuống mỗi dòng, «Về thứ tự mặc định»), lưu cùng chỗ (`nav_order.<user_id>`, `orderedNav`): dùng cho thanh dưới, trang Tiện ích và menu trên máy tính (kể cả «⋯»); khoá lạ bị bỏ, khu mới nối cuối theo mặc định, Cài đặt luôn cuối.
  Cùng danh sách (`UtilitiesList`) có ở *Cài đặt → Tài khoản → Tiện ích hay dùng*. Đang ở khu chưa ghim thì ô «Tiện ích» sáng. Thanh dưới luôn đủ chỗ cho 5 ô, không cuộn.
- Chỉ dùng token màu (mục 4). Bảng màu mặc định của Tailwind đã tắt: `bg-red-500` sẽ không có tác dụng.
- Không dùng `alert/confirm/prompt` và không dùng `<select>` thuần: dùng `useConfirm()`, `notifySuccess/notifyError`, `InlineSelect`.
- Tiền luôn qua `<Money>`/`formatVnd` (số nguyên VND). Ngày giờ qua `<DateTime>`/`format*` (giờ Việt Nam).
- Tìm kiếm phía client dùng `matchesVi(text, query)` (không dấu, đ → d).
- Đặt tên: route tiếng Việt không dấu gạch nối (`/desk/san-hang`, `/don/[code]`); file kebab-case tiếng Anh
  (`approvals-screen.tsx`); component PascalCase tiếng Anh; chuỗi giao diện tiếng Việt; gọi người dùng là «chị» ở desk, «bạn» ở website.
  Website và mọi tin gửi khách: người bán tự xưng «mình», gọi khách «bạn», **không bao giờ «chị»** (cách gọi nội bộ);
  cần ngôi thứ ba thì dùng tên người chọn (`store.picker_name`, `lib/picker.ts`), chưa đặt tên thì «người chọn».
  Bài e2e «website không gọi người bán là «chị»» (`e2e/routes.spec.ts`) và `api/tests/test_customer_voice.py` canh việc này.
- Activity (Next 16): rời trang thì trang **được giữ lại ẩn**, không bị huỷ. Sheet/Dialog trong `components/ui` đã tự đóng khi trang bị ẩn;
  menu/popup tự viết thì đóng trong cleanup của `useLayoutEffect`. Đăng xuất tải lại hẳn trang (`useLogout` đã làm).

## 3. Gọi API

Tất cả nằm trong `src/lib/api/`:

| File | Dùng khi |
|---|---|
| `client.ts` | `api.get/post/patch/put/delete`, `ApiError`, `Paginated<T>`, `errorMessage(err)`. Chạy được ở Server và Client Component. |
| `server.ts` | `serverFetch(path)` — Server Component cần cookie đăng nhập (đặt trong `<Suspense>`). |
| `auth.ts` | `useSession()`, `useLogin()`, `useLogout()`, kiểu `SessionUser`. |
| `<module>.ts` | Mỗi module backend một file: kiểu dữ liệu + hàm gọi + hook TanStack Query. |

- Trình duyệt gọi `/api/...` cùng origin; `next.config.ts` chuyển tiếp sang `API_ORIGIN` (mặc định `http://localhost:8010`). Cookie httpOnly tự đi kèm.
  Rewrites tính lúc build → bản chạy thật phải có `API_ORIGIN` khi `next build`.
- Lỗi luôn là `ApiError` với `message` tiếng Việt: lấy `detail` của API (chuỗi, hoặc mảng lỗi 422), không có thì câu mặc định theo mã.
  `isNetwork` = không tới được máy chủ (kể cả khi Next trả 500 dạng chữ vì API chưa chạy). `isUnauthorized` = 401.
- Mutation lỗi tự hiện toast (`notifyError`). Màn hình tự hiện lỗi tại chỗ thì đặt `meta: { silentError: true }`.
- Query không thử lại lỗi 4xx; lỗi mạng/5xx thử lại 1 lần.
- `Paginated<T>` = `{ items: T[]; total: number; page: number; size: number; pages: number }` (khớp `Paginated[T]` ở `api/app/core/pagination.py`; tham số `?page=&size=`).

Mẫu một file module:

```ts
// src/lib/api/control.ts
"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Paginated } from "./client";

export type ApprovalItem = { id: string; action: string; title: string; status: "pending" | "approved" | "returned"; created_at: string };

export const controlKeys = { approvals: (q: object) => ["control", "approvals", q] as const };

export function useApprovals(query: { status?: string; page?: number }) {
  return useQuery({ queryKey: controlKeys.approvals(query), queryFn: () => api.get<Paginated<ApprovalItem>>("/api/desk/approvals", { query }) });
}

export function useApprove() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<ApprovalItem>(`/api/desk/approvals/${id}/approve`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["control", "approvals"] }),
  });
}
```

Form: `react-hook-form` + `zodResolver(schema)`; `Input` nhận thẳng `{...register("x")}` và `error={errors.x?.message}` (mẫu: `src/app/desk/dang-nhap/login-form.tsx`).

Đăng nhập: khung `(app)` gọi `GET /api/desk/auth/me` — 401 thì chuyển `/desk/dang-nhap?next=…`, lỗi mạng thì báo «Chưa kết nối được máy chủ» + Thử lại.
Trang con vẫn được render (ẩn, `inert`) trong lúc chờ phiên, nên hook dữ liệu của trang có thể chạy trước; API tự chặn 401. Người dùng hiện tại: `useSession().user`.

## 4. Hệ thiết kế «Chàm»

Token khai báo một lần trong `src/app/globals.css` (sáng, tối, theo máy). Dùng qua lớp Tailwind:

| Token | Lớp | Dùng cho |
|---|---|---|
| `paper` | `bg-paper` | nền trang `#F6F6F2` |
| `surface` | `bg-surface` | thẻ, ô nhập, thanh điều hướng |
| `soft`, `soft-2` | `bg-soft`, `bg-soft-2` | nền phụ `#E1E3EC`; hover, nền chờ ảnh |
| `line`, `line-strong` | `border-line`, `border-line-strong` | đường kẻ; viền ô nhập |
| `ink`, `ink-2`, `ink-3` | `text-ink`… | chữ chính `#1C1D22`; chữ phụ; chữ mờ (chỉ gợi ý) |
| `accent`, `accent-hover`, `accent-wash`, `on-accent` | `bg-accent text-on-accent` | chàm `#2E3F8F`: hành động chính, mục đang chọn |
| `seal`, `seal-wash` | | đỏ son: «Chị quyết», con dấu, lỗi (bí danh `danger`) |
| `review`, `review-wash` | | vàng nâu: «AI làm, chị duyệt», cảnh báo (bí danh `warning`) |
| `auto`, `auto-wash` | | xanh cổ vịt: «AI tự làm», thành công (bí danh `success`) |

- Chữ: `font-sans` (Be Vietnam Pro, mặc định) và `font-display` (Bricolage Grotesque — tiêu đề, con số lớn). `h1–h4` tự dùng `font-display`, giãn 0.01em.
  Cỡ thường dùng: tiêu đề trang 26/30px ở website, 21/22px ở desk (do `PageHeader`), khối 20px, thẻ 15px đậm, thân 15–16px, phụ 13–14px.
- Góc: `rounded-md` = 4px là chuẩn; `rounded-sm` 2px; `rounded-lg` 6px (mép sheet); `rounded-full` chỉ cho dấu, chấm, công tắc.
- Khoảng cách: bội số 4px. Kích thước bố cục: `h-header` 56px, `h-tabbar` 64px, `w-sidebar` 248px, `max-w-page` 1120px, `max-w-prose` 40rem.
- Vùng an toàn điện thoại: `pb-safe`, `pt-safe`.
- Giao diện tối: tự theo máy; chọn tay bằng `useThemePreference()` (`src/lib/use-theme.ts`). Muốn xem một khối ở giao diện khác: đặt `data-theme="dark"` lên khối đó.
  `dark:` chỉ dùng khi thật cần (ảnh, minh hoạ).

## 5. Bộ component (`@/components/ui`)

Nhập từ một chỗ: `import { Button, Card, Money } from "@/components/ui";`

| Component | Ví dụ |
|---|---|
| `Button`, `ButtonLink`, `buttonClasses()` | `<Button variant="primary\|secondary\|ghost\|danger" size="sm\|md\|lg" loading block icon={<Check className="size-4" />}>Duyệt</Button>` · `<ButtonLink href="/dot">Xem đợt</ButtonLink>` |
| `IconButton`, `IconLink` | `<IconButton label="Lọc" icon={<SlidersHorizontal />} />` · `<IconLink href="/cua-toi" label="Giỏ hàng" icon={<ShoppingBag />} count={2} />` (bắt buộc `label`) |
| `Input`, `Textarea` | `<Input label="Số điện thoại" hint="…" error={errors.phone?.message} leading={<Search />} trailing="đ" {...register("phone")} />` |
| `InlineSelect` | `<InlineSelect label="Hãng giao" value={v} onChange={setV} options={[{ value: "ghn", label: "GHN", hint: "22.000đ" }]} />` · `appearance="inline"` để chen trong câu |
| `Checkbox`, `Radio`, `RadioGroup`, `Switch` | `<Checkbox label="Chỉ hàng Nhật" />` · `<RadioGroup name="pay" value={v} onChange={setV} options={[…]} />` · `<Switch label="Tự đăng" checked={on} onChange={setOn} />` |
| `Segmented` | `<Segmented aria-label="Mức tự chủ" value={lv} onChange={setLv} options={[{value:"auto",label:"Tự làm"},…]} />` (2–4 lựa chọn ngắn) |
| `Tabs`, `TabLinks` | `<Tabs aria-label="Trạng thái" value={t} onChange={setT} items={[{ value: "cho", label: "Chờ thanh toán", count: 3 }]} />` · `<TabLinks aria-label="Chăm khách" active="regulars" items={[{ key, href, label }]} />` (tab theo route) |
| `Chip`, `ChipRow`, `Toolbar`, `ToolbarSearch` | `<ChipRow><Chip selected count={38}>Tất cả</Chip>…</ChipRow>` (bộ lọc bấm được) · desk: `<Toolbar end={<ToolbarSearch aria-label="Tìm" … />}>{chips}</Toolbar>` |
| `Badge` | `<Badge tone="neutral\|accent\|success\|warning\|danger\|outline">Chờ chuyển khoản</Badge>` (nhãn tĩnh) |
| `LevelTag`, `LevelMark`, `LEVEL_LABELS` | `<LevelTag level="owner\|review\|auto" />` · `<LevelTag level="review">Chờ duyệt</LevelTag>` — vuông đỏ son / nửa tròn vàng nâu / tròn cổ vịt |
| `Seal` | `<Seal size={48} />` — con dấu «ĐÃ CHỌN», đi theo món hàng ở mọi nơi; desk thêm `chosen={1} total={24}` → «ĐÃ CHỌN 1/24» (website không hiện số) |
| `Card`, `CardLink`, `CardHeader`, `SectionLabel` | `<Card tone="default\|soft\|accent\|danger\|plain">` · `<CardHeader title="…" aside={<LevelTag … />} />` · `<SectionLabel>HÀNG ĐANG VỀ</SectionLabel>` |
| `Sheet`, `Dialog` | `<Sheet open={o} onClose={() => setO(false)} title="Lọc" footer={<Button>Áp dụng</Button>}>…</Sheet>` (dưới lên ở điện thoại, giữa màn hình ở máy tính) |
| `useConfirm()` | `if (await confirm({ title: "Loại món này?", message: "…", confirmLabel: "Loại", tone: "danger" })) …` |
| `notifySuccess`, `notifyError`, `notifyInfo` | `notifySuccess("Đã lưu")` · `notifyError(err)` (nhận `ApiError`, `Error` hoặc chuỗi) · `notifyInfo("…", { label: "Chuyển sang Tự xếp", onClick })` (trung tính, kèm một nút) |
| `ProgressBar`, `ScoreBar` | `<ProgressBar value={86} max={120} label="86 trên 120 suất" />` · `<ScoreBar label="Chất lượng" score={22} max={25} />` |
| `Skeleton`, `SkeletonList` | `<Skeleton className="h-5 w-40" />` · `<SkeletonList rows={3} />` |
| `EmptyState` | `<EmptyState icon={<Search />} title="Chưa có ứng viên" description="…" action={<Button>Ra đề</Button>} tone="error" />` |
| `PageHeader` | `<PageHeader title="Hôm nay" backHref="/desk" badge={<Badge>…</Badge>} actions={…} settings={{ href, label }} />` · desk tầng 1: `sections={…} active="…"` · `loading` (khung khi đang tải) · website thêm `eyebrow`, `description` |
| `ImageBox` | `<ImageBox src={url} alt="…" ratio="1/1\|4/5\|3/4\|4/3\|16/9" placeholder="Ảnh chị chụp" overlay={<Seal … />} priority />` · ảnh từ máy chủ ngoài (link ảnh nhà cung cấp chưa lưu) thêm `referrerPolicy="no-referrer"` |
| `Money` | `<Money value={385000} />` → 385.000đ · `compact` → 3,4 tr · `strike` |
| `DateTime`, `useNow()` | `<DateTime value={iso} format="date\|dayMonth\|time\|dateTime\|weekday\|relative" />` |
| `StatTile` | `<div className="grid grid-cols-3 gap-2"><StatTile value="9" label="đơn mới" href="/desk/don-hang" /></div>` |
| `DataList` | `<DataList items={[{ label: "Tạm tính", value: <Money value={385000} /> }, { label: "Tổng", value: …, strong: true }]} />` |
| `Timeline` | `<Timeline items={[{ title: "Rời kho Osaka", meta: "04/12", status: "done\|current\|todo" }]} />` |

Tiện ích (`src/lib`): `format.ts` (`formatVnd`, `formatVndCompact`, `formatNumber`, `formatPercent`, `formatDate`, `formatDayMonth`, `formatTime`,
`formatDateTime`, `formatWeekday`, `formatRelative`), `text.ts` (`normalizeVi`, `matchesVi`, `slugifyVi`), `cn.ts` (ghép className, lớp sau thắng).

Khung: `components/layout/brand.tsx` (`Brand`, `BrandMark`), `components/store/*` (đầu trang, thanh dưới, chân trang, `StorePlaceholder`),
`components/desk/*` (`DeskShell`, `DeskTopBar`, `UtilitiesList` + `UtilitiesScreen` (trang Tiện ích), `CommandProvider`, `DeskMoreMenu` + `relatedItems()`, `DeskPageFallback`), menu thả xuống dùng chung `components/ui/menu.tsx`.
Thanh thao tác dính đáy trên desk (`sticky bottom-[calc(var(--spacing-tabbar)+env(safe-area-inset-bottom,0px)+8px)] md:bottom-4`) đặt `<AiActionButton />`
(nút «Nói với AI» chỉ icon) ở đầu thanh; khi nút đó hiện, nút nổi tự ẩn. Thanh trong `Sheet` thì không đặt.
Desk: `src/lib/desk-sections.ts` (mục tầng 1 từng khu), `src/lib/use-url-param.ts` (`useUrlParam`).

## 6. Bản đồ route

### Website cho khách — `src/app/(store)/`

| Route | Màn hình | Chức năng |
|---|---|---|
| `/` | Kệ hàng đã chọn (trang chủ, hướng B) | e1, e2 |
| `/san-pham/[slug]` | Trang sản phẩm | e1, e2, e7, e8 |
| `/dot`, `/dot/[slug]` | Đợt gom đơn, chi tiết đợt | e3 |
| `/cua-toi` | «Của tôi»: tab «Giỏ hàng» (mặc định) và «Đơn của tôi» (`?tab=don`: đăng nhập bằng mã một lần, đơn trên máy này, tra một đơn). `/gio-hang` → `/cua-toi`, `/don` → `/cua-toi?tab=don` (chuyển hẳn, `next.config.ts`) | e4, e5 |
| `/dat-hang` | Đặt hàng một trang | e4 |
| `/don/[code]` | Theo dõi đơn (link gửi khách, giữ nguyên) | e5, g5 |
| `/nho-tim` | Nhờ tìm | e9 |
| `/dung-thu` | Dùng thử (sổ người dùng thử) | h8 |
| `/ve-nguoi-chon` | Về Hàng Chọn | — |
| `/hoi` | Hỏi trợ lý | e7 |

Điều hướng (thanh dưới điện thoại / menu trên máy tính): `src/lib/store-nav.ts` — Kệ hàng · Mua chung · Nhờ tìm · Dùng thử · Của tôi
(xe đẩy, kèm số món trong giỏ; đầu trang không còn nút giỏ riêng). Chân trang dùng cùng tên, thêm «Về Hàng Chọn» và «Hỏi trợ lý».
Bốn mục đầu mở bằng `StoreIntro` (`components/store/store-intro.tsx`): dòng nhỏ là tên mục, `<h1>` là khẩu hiệu
(«Ít nhưng mà chất...», «Mua chung để có giá tốt nhất...», «Mua cùng chuyên gia...», «Thử cùng, cho mình và cho mọi người...»).
Phiên khách («Của tôi»): `useCustomerMe()` / `useMyOrders()` trong `lib/api/orders.ts`, cookie `hc_customer` tách khỏi phiên bàn làm việc.

### Bàn làm việc — `src/app/desk/`

Nguồn duy nhất: `src/lib/desk-nav.ts` (`DESK_NAV` theo thứ tự công việc, `pinnedNav`, `DEFAULT_NAV_PINS`, `findDeskNav`; `also` = tiền tố khác cùng khu).

| Route | Khu | Chức năng |
|---|---|---|
| `/desk` | **Nhắc việc** (trang vào): tầng 1 `REMINDER_SECTIONS` — «Hôm nay» (`/desk`: chỉ lưới ô số liệu (`StatTile size="sm"`), 2 cột ở 390px, nhóm theo đường đi công việc do backend xếp (`stat_groups`, «Cần chị» luôn đủ ô), ô bằng 0 không có gì mới gom vào dòng mờ «Đang trống: …» (mỗi tên là link); mỗi ô mở nơi chứa dữ liệu, `StatTile fresh` = số việc mới từ lần chị mở nơi đó hoặc chấm — mốc theo người, `SeenTracker` trong khung desk gọi `POST /api/desk/control/seen/{seen}` khi trang đích mở, bảng nơi xem ở `src/lib/seen-routes.ts`) · «Chờ duyệt» (`/desk/duyet`, kèm số việc đang chờ) · «AI đã làm» (`/desk/ai-da-lam`: việc AI tự làm hôm nay theo loại + việc gần nhất có hoàn tác, «Xem tất cả» → `/desk/tro-giup-ai/nhat-ky`) | i1, i2, i4 |
| `/desk/san-hang` | Săn hàng (+ hồ sơ thẩm định) | a1–a7, b1–b7 |
| `/desk/ban-chon` | Bàn chọn (hàng công cụ: menu «Cột» hiện/thu gọn từng cột — cột gọn thành dải dọc tên + số, bấm mở lại — và xếp thứ tự cột (mũi tên lên/xuống, «Về mặc định»; chỉ là thứ tự hiển thị, áp cho kanban và tab điện thoại); lưu theo từng người `PATCH /api/desk/selection/board/prefs` `{hidden, order}`, dòng `app_settings` `ui.board_hidden.<user_id>` / `ui.board_order.<user_id>` — và ô «Đề tìm» `?de=<id>\|none` (nhãn «tên · ngày tạo (số món)») lọc cả bàn ở máy chủ; Săn hàng → đề → «⋯» «Xem trên Bàn chọn»); `/desk/ban-chon/[id]`: món đã chọn có «Hồ sơ chọn» (dải số sàng lọc, món đã loại — chỉ ở desk) + nút «Làm nội dung các kênh»; món đã loại có lý do loại + link món đã chọn cùng đề; bánh răng «Cài đặt» → *Bàn chọn → Cài đặt* (`SELECTION_SETTINGS_AREA`): `/desk/ban-chon/nguyen-tac` «Nguyên tắc» · `/desk/ban-chon/gu` «Gu của chị» · `/desk/ban-chon/cai-dat` «Bàn chọn» (số ngày thử) | c1–c6, e2 |
| `/desk/nhap-hang` | **Nhập hàng** (trước là «Nguồn cung»): Nhà cung cấp · Giá vốn · Đơn đặt · Hàng về · Chứng từ (`?tab=`), trang con `ncc/[id]`, `gia-von/[id]`, `don/[id]`, `lo/[id]`, `cai-dat` (tham số giá vốn). `/desk/nguon-cung*` chuyển hẳn về đây (giữ query) | d1–d7 |
| `/desk/san-pham` | Sản phẩm (mục chính, sau Bàn chọn): mỗi dòng hiện hai chiều — hồ sơ chọn (chọn n/m mẫu, ngày, thử bao lâu) và đường bán (nội dung x/6 → kênh đang bán → đơn). `/desk/san-pham/[id]` có ba tab qua `?tab=`: `chon` «Hồ sơ chọn» (mặc định; hồ sơ so sánh + dấu vết từng bước, chỉ đọc, link về trang từng bước), `ban` «Hồ sơ bán» (nội dung → lên kênh → khách hàng, số kênh mock ghi «giả lập»), `gia` «Giá và cách bán» (giá, cách bán, nhóm hàng, xuất xứ, thương hiệu/GTIN/khối lượng/nguồn cấp). Component: `product-screen.tsx`, `selection-trail.tsx`, `sales-dossier.tsx`, `product-editor.tsx` (`CommerceForm`), `stop-selling.tsx` (nút «Ngừng bán» / «Mở bán lại» ở đầu trang và tab Website của xưởng); phần chung hai trình sửa: `editor-parts.tsx`. `/san-pham/[slug]/ho-so-chon` cũ chuyển hẳn về trang sản phẩm qua `next.config.ts` | e1–e3, e6, e8–e10, g8 |
| `/desk/noi-dung` | Nội dung. «Xưởng» là bảng theo dõi theo món (`GET /api/desk/content/board`): mỗi sản phẩm đang bán/đang chuẩn bị (và đợt) một dòng, dải trạng thái Website · Facebook · Instagram · Threads · TikTok · Zalo (`board-parts.tsx`), số liệu bài đã đăng; tab tầng 2 theo bước (`?tab=` todo · review · scheduled · published), chip kênh `?kenh=`. «Lịch đăng» mở đầu bằng dải «Hôm nay». Hồ sơ nội dung `/desk/noi-dung/san-pham/[id]` (đầu mỗi tab kênh: dòng theo dõi tạo → duyệt → hẹn → đăng + số liệu bài): tab đầu «Website» sửa lời trang, ảnh, thông số, hỏi đáp, AI viết lại, đăng lên website (`components/catalog/desk/page-content-editor.tsx`), rồi tab từng mạng xã hội; `?kenh=` (vd. `facebook`, `website`) mở thẳng tab kênh đó | e1, e6, f1–f8 |
| `/desk/don-hang` | Đơn hàng | g1–g9 |
| `/desk/khach` | Khách, hộp thư | h1–h8 |
| `/desk/so-sach` | **Sổ sách**: Thu chi · Chi phí · Hoá đơn (`?tab=`) · Báo cáo (`/desk/so-sach/bao-cao`, báo cáo tuần; `/desk/bao-cao` chuyển về đây) | k1, k5, i5, f7 |
| `/desk/tro-giup-ai` | **Trợ giúp AI** (phần AI chung cả hệ thống, `AI_SECTIONS`): Mức tự chủ (`/desk/tro-giup-ai`) · Chi phí AI (`/chi-phi`, nơi duy nhất đặt trần tháng) · AI đã làm (`/nhat-ky`) · Lưu vết duyệt (`/nhat-ky?tab=luu-vet`) · Nhà cung cấp (`/nha-cung-cap`: nhà cung cấp AI, khoá API, model). Link cũ `/desk/tu-chu`, `/desk/tu-chu/chi-phi-ai`, `/desk/nhat-ky-ai`, `/desk/cai-dat/ai` chuyển về đây | i3, i4, k2, k3 |
| `/desk/tien-ich` | Tiện ích (điện thoại: ô cuối thanh dưới): mọi khu + ghim tối đa 4 | — |
| `/desk/cai-dat` | Cài đặt *(khu cuối, nhóm «Quản trị»; cũng ở menu tài khoản)* — chuyển tới tab đầu; tab tầng 2 theo URL (`SettingsHeader`): `cua-hang` · `tich-hop` · `nguoi-phu-giup` · `tai-khoan` (gồm chọn sáng/tối, «Tiện ích hay dùng») · `sao-luu`. Chỉ giữ phần chung cả hệ thống; cấu hình riêng của khu nằm sau bánh răng của khu (`SettingsHeader area`, `*_SETTINGS_AREA` trong `desk-sections.ts`): *Săn hàng → Cài đặt* = `/desk/san-hang/khung-cham` · `/desk/san-hang/nguon-hang`; *Nội dung → Cài đặt* = `/desk/noi-dung/giong` · `/desk/noi-dung/kenh-ban` («Kênh bán»: thẻ Website — câu giới thiệu, người chọn — rồi tài khoản từng mạng xã hội và sàn Shopee/TikTok Shop, gồm khoá webhook hộp thư; f4, h1, g9); *Đơn hàng → Cài đặt* = `/desk/don-hang/mau-tin` · `/desk/don-hang/nhan-tien` (tài khoản nhận chuyển khoản) · `/desk/don-hang/phi-giao` (phí giao mặc định) · `/desk/don-hang/nguong-ton` (ngưỡng báo sắp hết chung). Bánh răng «Kênh nhắn» của Khách và link ở Đơn hàng → Sàn mở thẳng thẻ kênh (`channelSettingsHref` → `/desk/noi-dung/kenh-ban#kenh-<kênh>`). `cua-hang` chỉ còn tên cửa hàng. Link cũ chuyển qua `next.config.ts`: `/desk/cai-dat/nguon-hang`, `/desk/cai-dat/mang-xa-hoi`, `/desk/noi-dung/mang-xa-hoi` → `kenh-ban`, `/desk/don-hang/van-hanh?tab=mau-tin` → `mau-tin` | k4, f4, h1, g2, g5, g8, g9 |
| `/desk/dang-nhap` | Đăng nhập (ngoài khung, không cần đăng nhập) | — |
| `/desk/kit` | Trưng bày hệ thiết kế (ngoài khung, không cần đăng nhập) | — |
| `/desk/kep` | Cửa sổ nhỏ của nút «Gửi sang Hàng Chọn» (ngoài khung, tự kiểm đăng nhập; `lib/clipper`) | a2 |
| `/desk/manifest.webmanifest` | Manifest PWA (phạm vi `/desk`) | — |

PWA: manifest ở `src/app/desk/manifest.webmanifest/route.ts`, icon ở `public/desk/` và `src/app/apple-icon.png`, favicon `src/app/icon.svg`.
Chưa có service worker (không chạy ngoại tuyến).

## 7. Kiểm tra

```bash
cd web
bun run typecheck && bun run lint && bun run test   # = scripts/check.sh web
bun run build                                       # tắt `bun dev` trước
bun run e2e                                         # Playwright khói: /, /desk/dang-nhap, /desk/kit ở 390px và 1280px
E2E_SHOTS=1 bun run e2e                             # kèm ảnh chụp ở test-results/shots/
../scripts/check.sh e2e                             # TOÀN BỘ Playwright trên hệ thống dựng riêng (CSDL e2e + dữ liệu mẫu
                                                    # + API :8019 + worker + web :3019), xem scripts/e2e.sh
```

`scripts/check.sh e2e` không cần bật tay gì: tự tạo CSDL `hangchon_e2e_<thư mục>`, chạy `app.seed --demo`, bật API, worker
(hàng đợi riêng) và `next dev` trong `.next-e2e`, đặt `E2E_API=1` để các bài cần dữ liệu thật chạy, rồi dọn sạch.
Bài chính: `e2e/lifecycle.spec.ts` (vòng đời một món hàng) và `e2e/routes.spec.ts` (mọi route, 390px + 1280px).

Bài khói chạy được khi API chưa chạy: lỗi tải `/api/*` được bỏ qua, nhưng trang phải hiện trạng thái trống/lỗi tử tế,
không lỗi console, không tràn ngang ở 390px. Thêm màn hình quan trọng thì thêm một dòng vào `e2e/smoke.spec.ts`.
Lưu ý Activity: trang đã rời vẫn nằm ẩn trong DOM, nên khi đếm phần tử trong Playwright hãy giới hạn trong vùng đang hiện (vd. `getByRole("main")`, phần tử `:visible`).

## 8. Ảnh nhà cung cấp (desk)

Phía chọn hàng dùng `components/sourcing/supplier-gallery.tsx`: `<SupplierGallery candidateId={id} />` (lưới ảnh, bấm xem lớn,
«Lấy ảnh và chi tiết», tự làm mới màn khác khi lấy xong) và `<CandidateThumb …/>` (ảnh nhỏ bấm mở thư viện, dùng ở bảng
so sánh). Danh sách dùng `thumb_url` của ứng viên. Không bao giờ dùng các component này ở website.
