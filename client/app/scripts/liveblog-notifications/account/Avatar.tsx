import React, { useState } from 'react';
import { initialsOf } from '../panel/notifications';

interface IProps {
    name: string;
    pictureUrl?: string;
    className: string;
}

/** A round picture, or the initials when there is no picture or it fails to load, like `sdUserAvatar`. */
export const Avatar: React.FunctionComponent<IProps> = ({ name, pictureUrl, className }) => {
    const [failed, setFailed] = useState<string | null>(null);

    if (pictureUrl && failed !== pictureUrl) {
        return (
            <span className={className} aria-hidden="true">
                <img
                    src={pictureUrl}
                    alt=""
                    style={{ width: '100%', height: '100%', borderRadius: '50%', objectFit: 'cover' }}
                    onError={() => setFailed(pictureUrl)}
                />
            </span>
        );
    }

    return <span className={className} aria-hidden="true">{initialsOf(name)}</span>;
};
