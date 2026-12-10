import { afterEach, describe, expect, it, vi } from "vitest";
import { fieldErrors, lastContactedLabel, parseContact } from "./contact";

describe("parseContact", () => {
  it("名前の前後の空白を落とす", () => {
    expect(parseContact({ name: "  Aya ", email: "aya@example.com" }).name).toBe("Aya");
  });

  it("不正な項目の名前を返す", () => {
    expect(fieldErrors({ name: " ", email: "aya@", lastContactedAt: "2026-01-10" })).toEqual([
      "name",
      "email",
      "lastContactedAt",
    ]);
  });
});

describe("lastContactedLabel", () => {
  const now = new Date("2026-01-10T12:00:00Z");
  const base = { name: "Aya", email: "aya@example.com" };

  it("連絡していなければ未連絡", () => {
    expect(lastContactedLabel(base, now)).toBe("未連絡");
  });

  it("7 日未満は日数で示す", () => {
    expect(lastContactedLabel({ ...base, lastContactedAt: "2026-01-10T01:00:00Z" }, now)).toBe("今日");
    expect(lastContactedLabel({ ...base, lastContactedAt: "2026-01-07T12:00:00Z" }, now)).toBe("3 日前");
  });

  it("7 日以上は日付で示す", () => {
    expect(lastContactedLabel({ ...base, lastContactedAt: "2025-12-01T12:00:00Z" }, now)).toBe("2025-12-01");
  });

  it("日付の区切りは日本時間で決める", () => {
    // UTC では 1 月 9 日だが、日本時間では 1 月 10 日の 0 時 30 分。
    expect(lastContactedLabel({ ...base, lastContactedAt: "2026-01-09T15:30:00Z" }, now)).toBe("今日");
    // UTC では 1 月 1 日だが、日本時間では 1 月 2 日。
    expect(lastContactedLabel({ ...base, lastContactedAt: "2026-01-01T16:00:00Z" }, now)).toBe("2026-01-02");
  });

  describe("動かす環境の TZ に依らない", () => {
    afterEach(() => {
      vi.unstubAllEnvs();
    });

    // 日付変更線の両側と、夏時間のある時間帯を選ぶ。
    for (const tz of ["UTC", "America/Los_Angeles", "Pacific/Kiritimati", "Pacific/Pago_Pago"]) {
      it(tz, () => {
        vi.stubEnv("TZ", tz);
        expect(lastContactedLabel({ ...base, lastContactedAt: "2026-01-10T01:00:00Z" }, now)).toBe("今日");
        expect(lastContactedLabel({ ...base, lastContactedAt: "2026-01-09T15:30:00Z" }, now)).toBe("今日");
        expect(lastContactedLabel({ ...base, lastContactedAt: "2026-01-07T12:00:00Z" }, now)).toBe("3 日前");
        expect(lastContactedLabel({ ...base, lastContactedAt: "2025-12-01T12:00:00Z" }, now)).toBe("2025-12-01");
      });
    }
  });
});
