import { AlertCircle, Eye, EyeOff } from "lucide-react";
import { useId, useState, type InputHTMLAttributes, type ReactNode } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { authMessages } from "@/i18n/messages/auth";
import { useT } from "@/i18n/use-t";
import { cn } from "@/lib/utils";

type InputProps = Omit<InputHTMLAttributes<HTMLInputElement>, "id">;

/**
 * A labelled input with its error messages, linked for assistive
 * technology (`aria-invalid`, `aria-describedby`). `hint` sits under the
 * label; `action` (a link such as « Forgot password? ») at its right.
 */
export function FormField({
  label,
  errors = [],
  hint,
  action,
  password = false,
  className,
  ...inputProps
}: InputProps & {
  label: string;
  errors?: string[];
  hint?: ReactNode;
  action?: ReactNode;
  /** A password input with a show/hide button. */
  password?: boolean;
}) {
  const t = useT(authMessages);
  const id = useId();
  const errorId = `${id}-error`;
  const hintId = `${id}-hint`;
  const [visible, setVisible] = useState(false);
  const invalid = errors.length > 0;
  const describedBy =
    [hint ? hintId : null, invalid ? errorId : null].filter(Boolean).join(" ") ||
    undefined;

  const input = (
    <Input
      id={id}
      aria-invalid={invalid || undefined}
      aria-describedby={describedBy}
      className={cn(
        "h-10",
        password && "pr-10",
        invalid && "border-destructive/60 focus-visible:ring-destructive/40",
        className,
      )}
      {...inputProps}
      type={password ? (visible ? "text" : "password") : inputProps.type}
    />
  );

  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between gap-3">
        <Label htmlFor={id}>{label}</Label>
        {action}
      </div>
      {hint ? (
        <p id={hintId} className="text-xs text-muted-foreground">
          {hint}
        </p>
      ) : null}
      {password ? (
        <div className="relative">
          {input}
          <button
            type="button"
            onClick={() => setVisible((shown) => !shown)}
            aria-label={t(visible ? "hidePassword" : "showPassword")}
            aria-pressed={visible}
            className="absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-r-lg text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring"
          >
            {visible ? (
              <EyeOff className="size-4" aria-hidden />
            ) : (
              <Eye className="size-4" aria-hidden />
            )}
          </button>
        </div>
      ) : (
        input
      )}
      {invalid ? (
        <ul id={errorId} className="space-y-1 text-xs text-destructive-text">
          {errors.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** Errors about the whole form (wrong password, too many attempts, …). */
export function FormErrors({ messages }: { messages: string[] }) {
  if (messages.length === 0) return null;
  return (
    <Alert variant="destructive">
      <AlertCircle aria-hidden />
      <AlertDescription className="text-foreground">
        {messages.map((message) => (
          <p key={message}>{message}</p>
        ))}
      </AlertDescription>
    </Alert>
  );
}
