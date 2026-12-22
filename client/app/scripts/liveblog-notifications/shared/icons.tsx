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
    upgrade: ['M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0', 'm16 12-4-4-4 4', 'M12 16V8'],
    logout: ['M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4', 'm16 17 5-5-5-5M21 12H9'],
    help: ['M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0', 'M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3', 'M12 17h.01'],
    lifebuoy: [
        'M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0',
        'M8 12a4 4 0 1 0 8 0a4 4 0 1 0 -8 0',
        'm4.9 4.9 4.3 4.3m5.6 0 4.3-4.3m-4.3 9.9 4.3 4.3m-9.9-4.3-4.3 4.3',
    ],
    github: [
        'M15 22v-4a4.8 4.8 0 0 0-1-3.5c3 0 6-2 6-5.5.08-1.25-.27-2.48-1-3.5.28-1.15.28-2.35 0-3.5 0 0-1 0-3 1.5'
            + '-2.64-.5-5.36-.5-8 0C6 2 5 2 5 2c-.3 1.15-.3 2.35 0 3.5A5.4 5.4 0 0 0 4 9c0 3.5 3 5.5 6 5.5'
            + '-.39.49-.68 1.05-.85 1.65-.17.6-.22 1.23-.15 1.85v4',
        'M9 18c-4.51 2-5-2-7-2',
    ],
    info: ['M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0', 'M12 16v-4', 'M12 8h.01'],
    external: ['M15 3h6v6', 'M10 14 21 3', 'M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6'],
    undo: ['M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8', 'M3 3v5h5'],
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
