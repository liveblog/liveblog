import React from 'react';

const PATHS = {
    bell: [
        'M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9',
        'M10.3 21a1.94 1.94 0 0 0 3.4 0',
    ],
    close: ['M18 6 6 18M6 6l12 12'],
    checks: ['M18 6 7 17l-5-5', 'm22 10-7.5 7.5L13 16'],
    user: ['M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2'],
    card: ['M2 10h20'],
    logout: ['M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4', 'm16 17 5-5-5-5M21 12H9'],
};

export type IconName = keyof typeof PATHS;

interface IProps {
    name: IconName;
    size?: number;
    className?: string;
}

export const Icon: React.FunctionComponent<IProps> = ({ name, size = 16, className }) => (
    <svg
        className={className}
        width={size}
        height={size}
        viewBox="0 0 24 24"
        aria-hidden="true"
        focusable="false"
        fill="none"
        stroke="currentColor"
        strokeWidth={1.8}
        strokeLinecap="round"
        strokeLinejoin="round"
        style={{ display: 'block', flex: 'none' }}
    >
        {PATHS[name].map((d) => <path key={d} d={d} />)}
        {name === 'user' && <circle cx="12" cy="7" r="4" />}
        {name === 'card' && <rect x="2" y="5" width="20" height="14" rx="2" />}
    </svg>
);
