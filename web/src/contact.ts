import { differenceInCalendarDays, format } from "date-fns";
import { z } from "zod";

export const ContactSchema = z.object({
  name: z.string().trim().min(1),
  email: z.email(),
  lastContactedAt: z.iso.datetime().optional(),
});

export type Contact = z.infer<typeof ContactSchema>;

export function parseContact(input: unknown): Contact {
  return ContactSchema.parse(input);
}

export function fieldErrors(input: unknown): string[] {
  const result = ContactSchema.safeParse(input);
  if (result.success) return [];
  return result.error.issues.map((issue) => issue.path.join("."));
}

// 日付の区切りは、実行環境の時間帯ではなく、この時間帯で決める。環境によって「今日」と「1 日前」が入れ替わらないようにする。
export const LABEL_TIME_ZONE = "Asia/Tokyo";

// 指定した時間帯での暦日を、実行環境の時間帯の 0 時の Date で表す。
// date-fns の関数は実行環境の時間帯で暦日を数えるので、こうして渡すと、環境の時間帯に依らない結果になる。
function calendarDay(date: Date, timeZone: string): Date {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    year: "numeric",
    month: "numeric",
    day: "numeric",
  }).formatToParts(date);
  const part = (type: Intl.DateTimeFormatPartTypes) => Number(parts.find((p) => p.type === type)?.value);
  return new Date(part("year"), part("month") - 1, part("day"));
}

export function lastContactedLabel(contact: Contact, now: Date, timeZone: string = LABEL_TIME_ZONE): string {
  if (!contact.lastContactedAt) return "未連絡";
  const at = calendarDay(new Date(contact.lastContactedAt), timeZone);
  const days = differenceInCalendarDays(calendarDay(now, timeZone), at);
  if (days === 0) return "今日";
  if (days < 7) return `${days} 日前`;
  return format(at, "yyyy-MM-dd");
}
