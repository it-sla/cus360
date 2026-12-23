import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

/** A prepaid or free-domicile shipment with no amount yet is unbilled, not free.
 *  FC is billed at destination and NON_REV/RTS are never billed, so their zero is final. */
export const awaitingBill = (payTerm: string | null | undefined, amount: number | string | null | undefined) =>
  ['PP', 'FD'].includes((payTerm ?? '').trim().toUpperCase()) && !Number(amount);

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
