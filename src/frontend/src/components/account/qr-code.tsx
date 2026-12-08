import { useMemo } from "react";
import { encode } from "uqr";

/**
 * A QR code drawn as SVG squares (no HTML injected). Always dark on white,
 * whatever the theme, so every authenticator app can read it.
 */
export function QrCode({
  value,
  label,
  className,
}: {
  value: string;
  /** What the code holds, for assistive technology. */
  label: string;
  className?: string;
}) {
  const { path, size } = useMemo(() => {
    const qr = encode(value, { ecc: "M", border: 2 });
    let d = "";
    qr.data.forEach((row, y) => {
      row.forEach((dark, x) => {
        if (dark) d += `M${x} ${y}h1v1h-1z`;
      });
    });
    return { path: d, size: qr.size };
  }, [value]);

  return (
    <svg
      viewBox={`0 0 ${size} ${size}`}
      role="img"
      aria-label={label}
      shapeRendering="crispEdges"
      className={className}
    >
      <rect width={size} height={size} fill="#ffffff" />
      <path d={path} fill="#111111" />
    </svg>
  );
}
