export function LoadError({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="notice" role="alert">
      <p>The glasses list could not be loaded. Check your connection, then try again.</p>
      <button type="button" className="button" onClick={onRetry}>
        Try again
      </button>
    </div>
  );
}
