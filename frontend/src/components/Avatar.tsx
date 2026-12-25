import type { CSSProperties } from "react";
import { cx, initials } from "../lib/format";

interface AvatarProps {
  name: string;
  color: string;
  size?: number;
  speaking?: boolean;
  dim?: boolean;
  title?: string;
}

/** Initials in a coloured ring; the ring pulses while the character is speaking. */
export function Avatar({ name, color, size = 40, speaking = false, dim = false, title }: AvatarProps) {
  const style = { "--c": color, width: size, height: size, fontSize: Math.round(size * 0.36) } as CSSProperties;
  return (
    <span className={cx("avatar", speaking && "avatar-speaking", dim && "avatar-dim")} style={style} title={title ?? name} aria-hidden="true">
      {initials(name)}
    </span>
  );
}
