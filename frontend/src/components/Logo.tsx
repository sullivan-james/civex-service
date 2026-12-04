/** The Civex logo (brand/civex-*.svg): an open ring holding a record, and the
 * lowercase wordmark whose i is a square. Ink follows the theme (currentColor);
 * the green is the brand's own. */
export const BRAND_GREEN = '#1F8A70'

export function LogoMark({ className = 'h-7 w-7' }: { className?: string }) {
  return (
    <svg aria-hidden viewBox="4 4 92 92" className={className}>
      <path
        d="M74.04 25.96A34 34 0 1 0 74.04 74.04"
        fill="none"
        stroke="currentColor"
        strokeWidth="16"
        strokeLinecap="round"
      />
      <circle cx="50" cy="50" r="10" fill={BRAND_GREEN} />
    </svg>
  )
}

function WordmarkShapes() {
  return (
    <>
      <path
        fill="currentColor"
        d="M297 768.0Q225 768.0 166.5 738.0Q108 708.0 74.0 651.0Q40 594.0 40 513.0V499.0Q40 418.0 74.0 361.0Q108 304.0 166.5 274.0Q225 244.0 297 244.0Q368 244.0 419.0 269.0Q470 294.0 501.5 337.5Q533 381.0 543 436.0L421 462.0Q417 432.0 403.0 408.0Q389 384.0 363.5 370.0Q338 356.0 300 356.0Q262 356.0 231.5 372.5Q201 389.0 183.5 421.5Q166 454.0 166 501.0V511.0Q166 558.0 183.5 590.5Q201 623.0 231.5 639.5Q262 656.0 300 656.0Q357 656.0 386.5 626.5Q416 597.0 424 549.0L546 578.0Q533 631.0 501.5 674.5Q470 718.0 419.0 743.0Q368 768.0 297 768.0ZM615 754.0V258.0H741V754.0ZM950 754.0 792 258.0H926L1041 662.0H1059L1174 258.0H1308L1150 754.0ZM1571 768.0Q1497 768.0 1440.5 736.5Q1384 705.0 1352.5 647.5Q1321 590.0 1321 512.0V500.0Q1321 422.0 1352.0 364.5Q1383 307.0 1439.0 275.5Q1495 244.0 1569 244.0Q1642 244.0 1696.0 276.5Q1750 309.0 1780.0 366.5Q1810 424.0 1810 500.0V543.0H1449Q1451 594.0 1487.0 626.0Q1523 658.0 1575 658.0Q1628 658.0 1653.0 635.0Q1678 612.0 1691 584.0L1794 638.0Q1780 664.0 1753.5 694.5Q1727 725.0 1683.0 746.5Q1639 768.0 1571 768.0ZM1450 449.0H1682Q1678 406.0 1647.5 380.0Q1617 354.0 1568 354.0Q1517 354.0 1487.0 380.0Q1457 406.0 1450 449.0ZM1811 754.0 1991 504.0 1813 258.0H1959L2072 423.0H2090L2203 258.0H2349L2171 504.0L2351 754.0H2203L2090 587.0H2072L1959 754.0Z"
      />
      <rect
        x="598"
        y="40"
        width="160"
        height="160"
        rx="25.6"
        fill={BRAND_GREEN}
      />
    </>
  )
}

/** Mark and wordmark together, spaced and aligned as in brand/civex-logo.svg. */
export function FullLogo({ className = 'h-7' }: { className?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 3483 1000" className={className}>
      <g transform="translate(-45.6 -24) scale(10.7)">
        <path
          d="M74.04 25.96A34 34 0 1 0 74.04 74.04"
          fill="none"
          stroke="currentColor"
          strokeWidth="16"
          strokeLinecap="round"
        />
        <circle cx="50" cy="50" r="10" fill={BRAND_GREEN} />
      </g>
      <g transform="translate(1091.828 0)">
        <WordmarkShapes />
      </g>
    </svg>
  )
}
