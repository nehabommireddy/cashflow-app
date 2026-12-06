import type { ButtonHTMLAttributes } from "react";

type Variant = "primary" | "accent" | "ghost";

const styles: Record<Variant, string> = {
  primary: "bg-primary text-white hover:bg-black",
  // The single accent: main call to action only.
  accent: "bg-accent text-ink hover:brightness-95",
  ghost: "border border-line bg-transparent text-ink hover:bg-panel",
};

export function Button({
  variant = "primary",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      className={`inline-flex h-10 items-center justify-center gap-2 rounded-btn px-4 text-sm font-medium transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:opacity-50 ${styles[variant]} ${className}`}
      {...props}
    />
  );
}
