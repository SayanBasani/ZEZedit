import React from 'react';

export interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  children: React.ReactNode;
  interactive?: boolean;
}

export const Card: React.FC<CardProps> = ({
  children,
  interactive = false,
  className = '',
  ...props
}) => {
  return (
    <div
      className={`bg-surface border border-border rounded-xl p-4 sm:p-5 shadow-xs dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.03)] transition-colors duration-150 ${
        interactive ? 'hover:border-border-focus hover:bg-surface-hover/50 cursor-pointer' : ''
      } ${className}`}
      {...props}
    >
      {children}
    </div>
  );
};
