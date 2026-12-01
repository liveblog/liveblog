interface IFlagUser {
    _id: string;
    display_name: string; // eslint-disable-line camelcase
}

interface IEditFlag {
    // a user deleted while editing comes back as null
    users: Array<IFlagUser | null>;
}

type EditFlagState = 'mine' | 'other' | 'many';
type EditFlagVariant = 'me' | 'one' | 'meAndOne' | 'meAndMore' | 'two' | 'twoAndMore';

interface IEditFlagInfo {
    state: EditFlagState;
    variant: EditFlagVariant;
    // in the order they opened the post
    others: IFlagUser[];
}

const getUsers = (flag?: IEditFlag): IFlagUser[] => (flag?.users || []).filter(Boolean) as IFlagUser[];

const getVariant = (includesMe: boolean, othersCount: number): EditFlagVariant => {
    if (includesMe) {
        return othersCount === 1 ? 'meAndOne' : 'meAndMore';
    }

    return othersCount === 2 ? 'two' : 'twoAndMore';
};

export const describeEditFlag = (flag: IEditFlag | undefined, currentUserId: string): IEditFlagInfo | null => {
    const users = getUsers(flag);
    const others = users.filter((user) => user._id !== currentUserId);

    if (users.length === 0) {
        return null;
    }

    if (users.length === 1) {
        return others.length ?
            { state: 'other', variant: 'one', others: others } :
            { state: 'mine', variant: 'me', others: others };
    }

    return { state: 'many', variant: getVariant(others.length < users.length, others.length), others: others };
};

export const hasOtherEditors = (flag: IEditFlag | undefined, currentUserId: string): boolean =>
    getUsers(flag).some((user) => user._id !== currentUserId);
