import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PlainText } from "./plain-text";

describe("PlainText", () => {
  it("tách dòng tiêu đề và các ý gạch đầu dòng trong cùng khối thành đoạn + danh sách", () => {
    const html = renderToStaticMarkup(<PlainText text={"**Điều mình chưa ưng:**\n- Ý một dài.\n- Ý hai."} />);
    expect(html).toContain("<p class=\"my-2\"><strong>Điều mình chưa ưng:</strong></p>");
    expect(html).toContain("<li>Ý một dài.</li><li>Ý hai.</li>");
    expect(html).not.toContain("<br/>");
  });

  it("giữ xuống dòng trong đoạn thường", () => {
    expect(renderToStaticMarkup(<PlainText text={"Dòng một\nDòng hai"} />)).toContain("Dòng một<br/>Dòng hai");
  });
});
