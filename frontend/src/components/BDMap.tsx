"use client";

import { useMemo } from "react";

/**
 * A self-contained SVG map of Bangladesh. No external tiles, no API key.
 *
 * Points use a simple equirectangular projection inside the country's bounding
 * box. A filled polygon traces the country's rough outline so the network sits
 * in a recognisable shape; warehouse ↔ customer arcs are drawn as straight
 * lines (great-circle distance is what the model uses).
 */

const BOUNDS = { minLat: 20.6, maxLat: 26.7, minLon: 88.0, maxLon: 92.7 };
const PAD = 26;

// Rough national outline (lat, lon), enough to read the shape at a glance.
const OUTLINE: Array<[number, number]> = [
  [26.6, 88.2],
  [25.8, 88.1],
  [25.0, 89.0],
  [24.9, 89.4],
  [24.4, 89.6],
  [24.1, 90.1],
  [23.9, 90.4],
  [23.4, 90.5],
  [22.8, 90.4],
  [22.4, 90.7],
  [22.2, 91.8],
  [21.6, 92.2],
  [21.4, 91.9],
  [21.8, 91.3],
  [21.4, 90.9],
  [21.0, 90.5],
  [20.8, 89.9],
  [21.6, 89.5],
  [22.4, 89.4],
  [22.8, 89.0],
  [23.3, 88.6],
  [24.0, 88.3],
  [24.8, 88.3],
  [25.6, 88.1],
  [26.6, 88.2],
];

export interface MapWarehouse {
  name: string;
  latitude: number;
  longitude: number;
  assigned_demand?: number;
}

export interface MapCustomer {
  name: string;
  latitude: number;
  longitude: number;
  warehouse: string | null;
  daily_demand?: number;
}

interface Props {
  width?: number;
  height?: number;
  warehouses: MapWarehouse[];
  customers?: MapCustomer[];
  showCustomers?: boolean;
  highlightWarehouse?: string | null;
  className?: string;
}

export default function BDMap({
  width = 720,
  height = 560,
  warehouses,
  customers = [],
  showCustomers = true,
  highlightWarehouse = null,
  className,
}: Props) {
  const project = useMemo(() => {
    const spanLat = BOUNDS.maxLat - BOUNDS.minLat;
    const spanLon = BOUNDS.maxLon - BOUNDS.minLon;
    return (lat: number, lon: number): [number, number] => {
      const x = PAD + ((lon - BOUNDS.minLon) / spanLon) * (width - 2 * PAD);
      const y = PAD + ((BOUNDS.maxLat - lat) / spanLat) * (height - 2 * PAD);
      return [x, y];
    };
  }, [width, height]);

  const outlinePath = useMemo(() => {
    return OUTLINE.map(([lat, lon], i) => {
      const [x, y] = project(lat, lon);
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ") + " Z";
  }, [project]);

  const whPoints = useMemo(
    () => warehouses.map((w) => ({ ...w, xy: project(w.latitude, w.longitude) })),
    [warehouses, project]
  );
  const whByName = useMemo(() => {
    const m = new Map<string, [number, number]>();
    whPoints.forEach((w) => m.set(w.name, w.xy));
    return m;
  }, [whPoints]);

  const custPoints = useMemo(
    () =>
      customers.map((c) => ({
        ...c,
        xy: project(c.latitude, c.longitude),
        to: c.warehouse ? whByName.get(c.warehouse) ?? null : null,
      })),
    [customers, project, whByName]
  );

  const maxDemand = useMemo(
    () => Math.max(1, ...whPoints.map((w) => w.assigned_demand || 1)),
    [whPoints]
  );

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      width="100%"
      className={className}
      role="img"
      aria-label="Network map of Bangladesh"
    >
      <rect x={0} y={0} width={width} height={height} fill="#0b1220" />
      <path
        d={outlinePath}
        fill="#13203a"
        stroke="#2b3a5e"
        strokeWidth={1.5}
      />
      <text x={width / 2} y={16} fill="#5b6b8c" fontSize={12} textAnchor="middle">
        BANGLADESH
      </text>

      {showCustomers &&
        custPoints.map((c, i) => {
          const dim = c.to === null ? true : false;
          return (
            <g key={`c${i}`}>
              {c.to && (
                <line
                  x1={c.xy[0]}
                  y1={c.xy[1]}
                  x2={c.to[0]}
                  y2={c.to[1]}
                  stroke={dim ? "#3a2a2a" : "#23314f"}
                  strokeWidth={0.6}
                  opacity={0.5}
                />
              )}
              <circle
                cx={c.xy[0]}
                cy={c.xy[1]}
                r={1.7}
                fill={dim ? "#6b4040" : "#3b82f6"}
                opacity={0.55}
              />
            </g>
          );
        })}

      {whPoints.map((w, i) => {
        const r = 6 + (10 * (w.assigned_demand || 0)) / maxDemand;
        const hl = highlightWarehouse === w.name;
        return (
          <g key={`w${i}`}>
            <circle
              cx={w.xy[0]}
              cy={w.xy[1]}
              r={r}
              fill="rgba(16,185,129,0.12)"
              stroke={hl ? "#34d399" : "#10b981"}
              strokeWidth={hl ? 3 : 1.5}
            />
            <circle cx={w.xy[0]} cy={w.xy[1]} r={3} fill="#10b981" />
            <text
              x={w.xy[0]}
              y={w.xy[1] - r - 4}
              fill="#d1fae5"
              fontSize={11}
              textAnchor="middle"
            >
              {w.name}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
