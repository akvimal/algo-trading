import type { OrderBlock } from "../api/types";
import { formatPrice } from "../format";
import { defaultLevel, type Action } from "./tradeModel";

/** A zone as the chart has it loaded, with the timeframe it was found on ("15m"). */
export type SuggestZone = Pick<OrderBlock, "kind" | "proximal" | "distal" | "mitigated"> & { tf: string };

export type Suggestion = { price: number; why: string; action: Action };

type Input = {
  field: "entry" | "stop" | "target";
  action: Action;
  /** The live price. */
  price: number | null;
  /** The waiting order's own entry, when there is one: stop and target are measured from where the trade opens. */
  entry?: number | null;
  /** The stop already on the ticket, so a target is measured against the risk actually planned. */
  stop?: number | null;
  typicalMove?: number | null;
  minRR?: number;
  zones?: SuggestZone[];
};

// A zone stop closer than half a typical bar is inside the noise; further than five it is a different trade.
const NEAREST_STOP = 0.5;
const FURTHEST_STOP = 5;

const round = (v: number) => Number(v.toFixed(v >= 100 ? 2 : v >= 1 ? 3 : 6));
const zoneName = (z: SuggestZone) => `${z.tf} ${z.kind} zone ${formatPrice(Math.min(z.proximal, z.distal))}–${formatPrice(Math.max(z.proximal, z.distal))}`;

/** A starting stop, target or entry for the person to drag: the stop goes just past the nearest untested zone behind the trade and the
 * target just short of the nearest one ahead of it, as long as that pays the minimum reward-to-risk. Without a usable zone, both are
 * measured in the chart's typical bar move (see defaultLevel). Null when there is no price to work from. */
export function suggestLevel({ field, action, price, entry = null, stop = null, typicalMove = null, minRR = 2, zones = [] }: Input): Suggestion | null {
  const base = field === "entry" ? price : entry ?? price;
  const plain = defaultLevel(field, action, base, typicalMove, minRR);
  if (plain == null || base == null) return null;
  if (field === "entry") return { price: plain, action, why: "A short way back from the current price." };

  const move = typicalMove != null && Number.isFinite(typicalMove) && typicalMove > 0 ? typicalMove : null;
  const buy = action === "BUY";
  const down = buy ? -1 : 1; // the direction that loses
  const buffer = move != null ? move * 0.25 : base * 0.0005;
  const untested = zones.filter((z) => !z.mitigated);

  if (field === "stop") {
    const behind = untested
      .filter((z) => z.kind === (buy ? "demand" : "supply"))
      .map((z) => ({ z, level: z.distal + down * buffer }))
      .map((c) => ({ ...c, away: (c.level - base) * down }))
      .filter((c) => c.level > 0 && c.away > 0 && (move == null || (c.away >= move * NEAREST_STOP && c.away <= move * FURTHEST_STOP)))
      .sort((a, b) => a.away - b.away)[0];
    if (behind) return { price: round(behind.level), action, why: `Just ${buy ? "below" : "above"} the ${zoneName(behind.z)}.` };
    return { price: plain, action, why: move != null ? "One typical bar move away: no zone close enough." : "A small share of the price: not enough candles to measure a typical move." };
  }

  const reach = Math.max(2, Number.isFinite(minRR) ? minRR : 2);
  const planned = stop != null && (stop - base) * down > 0 ? (stop - base) * down : null;
  const risk = planned ?? Math.abs((defaultLevel("stop", action, base, typicalMove) ?? base) - base);
  const byRisk = planned != null ? round(base - down * planned * reach) : plain;
  const ahead = untested
    .filter((z) => z.kind === (buy ? "supply" : "demand") && (z.proximal - base) * -down > 0)
    .sort((a, b) => Math.abs(a.proximal - base) - Math.abs(b.proximal - base))[0];
  const multiple = `${reach}× the ${planned != null ? "stop distance" : "usual stop distance"}.`;
  if (!ahead) return { price: byRisk, action, why: multiple };

  const level = ahead.proximal + down * buffer;
  const rr = risk > 0 ? ((level - base) * -down) / risk : 0;
  const needed = Number.isFinite(minRR) && minRR > 0 ? minRR : 2;
  if (rr >= needed) return { price: round(level), action, why: `Just short of the ${zoneName(ahead)}.` };
  const inTheWay = rr > 0 ? `at about ${rr.toFixed(1)}R` : "right at the entry";
  return { price: byRisk, action, why: `${multiple} The ${zoneName(ahead)} is in the way, ${inTheWay}.` };
}
