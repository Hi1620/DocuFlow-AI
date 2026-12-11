export function LogoMark({ size = 32 }: { size?: number }) {
  return (
    <svg
      className="brand__mark"
      width={size}
      height={size}
      viewBox="0 0 32 32"
      aria-hidden="true"
    >
      <rect width="32" height="32" rx="8" fill="#4F46E5" />
      <path d="M9 8.5h9.2L23 13.2V23.5H9V8.5Z" fill="#fff" />
      <path d="M18.2 8.5V13.2H23" fill="#C7D2FE" />
      <path d="M12 17.2h7M12 20.2h5" stroke="#4F46E5" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}
