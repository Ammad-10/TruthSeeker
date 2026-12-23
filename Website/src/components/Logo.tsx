/**
 * Logo – Truth Seeker
 *
 * Shared brand lockup: the shield badge (app-icon style, works on any
 * background) next to the "Truth Seeker" wordmark. The wordmark uses the
 * current text color so it adapts to light/dark themes.
 */

import { cn } from "@/lib/utils";

// BASE_URL keeps the image path correct even if the app is deployed in a subfolder.
const logoSrc = `${import.meta.env.BASE_URL}truthseeker-mark.png`;

// Centralized sizes keep the logo consistent across navbar, auth, and footer.
const SIZES = {
  sm: { img: "h-7 w-7", text: "text-sm font-semibold" },
  md: { img: "h-9 w-9", text: "text-xl font-bold" },
  lg: { img: "h-10 w-10", text: "text-xl font-bold" },
} as const;

type LogoProps = {
  size?: keyof typeof SIZES;
  showText?: boolean;
  className?: string;
};

const Logo = ({ size = "md", showText = true, className }: LogoProps) => {
  const s = SIZES[size];
  return (
    <span className={cn("flex items-center gap-2.5", className)}>
      <img
        src={logoSrc}
        alt="Truth Seeker logo"
        width={40}
        height={40}
        className={cn("object-contain", s.img)}
      />
      {showText && (
        <span className={cn("whitespace-nowrap font-display tracking-tight", s.text)}>
          Truth Seeker
        </span>
      )}
    </span>
  );
};

export default Logo;
