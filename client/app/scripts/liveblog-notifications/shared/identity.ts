export interface IIdentity {
    _id: string;
    user_type?: string; // eslint-disable-line camelcase
    display_name?: string; // eslint-disable-line camelcase
    username?: string;
    picture_url?: string; // eslint-disable-line camelcase
}

export const nameOf = (user: IIdentity): string => user.display_name || user.username || '';

export const initialsOf = (name: string): string =>
    (name || '').replace(/\W*(\w)\w*/g, '$1').toUpperCase();
