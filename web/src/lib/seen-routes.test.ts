import { describe, expect, it } from "vitest";
import { seenFor } from "./seen-routes";

describe("nơi xem của ô «Hôm nay»", () => {
  it("đúng trang (không tính trang con), mục ?tab= phải khớp", () => {
    expect(seenFor("/desk/duyet", null)).toBe("approvals");
    expect(seenFor("/desk/ai-da-lam", null)).toBe("ai");
    expect(seenFor("/desk/tro-giup-ai/nhat-ky", null)).toBe("ai");
    expect(seenFor("/desk/tro-giup-ai/nhat-ky", "luu-vet")).toBeUndefined();
    expect(seenFor("/desk/don-hang", null)).toBe("orders");
    expect(seenFor("/desk/don-hang/abc", null)).toBeUndefined();
    expect(seenFor("/desk/don-hang/van-hanh", null)).toBe("cash");
    expect(seenFor("/desk/don-hang/van-hanh", "tien")).toBe("cash");
    expect(seenFor("/desk/don-hang/van-hanh", "ton")).toBe("stock");
    expect(seenFor("/desk/don-hang/van-hanh", "doi-tra")).toBeUndefined();
    expect(seenFor("/desk/nhap-hang", "lo-hang")).toBe("inbound");
    expect(seenFor("/desk/nhap-hang", null)).toBeUndefined();
    expect(seenFor("/desk", null)).toBeUndefined();
  });
});
