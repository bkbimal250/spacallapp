import React from 'react';

export function Card({ title, description, action, children, className = '' }) {
    return <section className={`rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5 ${className}`}>
        {(title || action) && <div className="mb-4 flex flex-wrap items-start justify-between gap-3"><div>{title && <h2 className="font-semibold text-text-primary">{title}</h2>}{description && <p className="mt-1 text-sm text-text-secondary">{description}</p>}</div>{action}</div>}
        {children}
    </section>;
}

export function Button({ children, variant = 'primary', className = '', ...props }) {
    const colors = variant === 'danger' ? 'bg-danger text-white hover:opacity-90' : variant === 'quiet' ? 'border border-border bg-card text-text-primary hover:bg-background' : 'bg-primary text-white hover:opacity-90';
    return <button className={`inline-flex min-h-9 items-center justify-center rounded-lg px-3 py-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${colors} ${className}`} {...props}>{children}</button>;
}

export function Badge({ children, tone = 'neutral' }) {
    const colors = { good: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300', bad: 'bg-danger/10 text-danger', warn: 'bg-amber-500/10 text-amber-900 dark:text-amber-200', neutral: 'bg-background text-text-secondary' };
    return <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${colors[tone] || colors.neutral}`}>{children}</span>;
}

export function Field({ label, children, hint }) {
    return <label className="block text-sm font-medium text-text-primary">{label}{children}{hint && <span className="mt-1 block text-xs font-normal text-text-secondary">{hint}</span>}</label>;
}

export function Input(props) { return <input {...props} className={`mt-1 block min-h-10 w-full rounded-lg border border-border bg-card px-3 py-2 text-sm text-text-primary outline-none focus:border-primary ${props.className || ''}`} />; }
export function Select(props) { return <select {...props} className={`mt-1 block min-h-10 w-full rounded-lg border border-border bg-card px-3 py-2 text-sm text-text-primary outline-none focus:border-primary ${props.className || ''}`} />; }

export function Skeleton({ className = 'h-20' }) { return <div aria-hidden="true" className={`animate-pulse rounded-xl bg-background ${className}`} />; }
export function EmptyState({ title, detail }) { return <div className="rounded-lg border border-dashed border-border px-4 py-8 text-center"><p className="font-medium">{title}</p>{detail && <p className="mt-1 text-sm text-text-secondary">{detail}</p>}</div>; }
export function TableWrap({ children }) { return <div className="overflow-x-auto rounded-lg border border-border"><table className="w-full min-w-[640px] text-left text-sm">{children}</table></div>; }
