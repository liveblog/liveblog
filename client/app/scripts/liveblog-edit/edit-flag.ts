interface IFlagUser {
    _id: string;
    display_name: string;
}

interface IEditFlag {
    users: Array<IFlagUser | null>;
}

export type EditFlagState = 'mine' | 'other' | 'many';

// which sentence to show; names beyond the first two collapse into "N more"
export type EditFlagVariant = 'me' | 'one' | 'meAndOne' | 'meAndMore' | 'two' | 'twoAndMore';

export interface IEditFlagInfo {
    state: EditFlagState;
    variant: EditFlagVariant;
    includesMe: boolean;
    // other editors, in the order they opened the post
    others: IFlagUser[];
}

export const describeEditFlag = (flag: IEditFlag | undefined, currentUserId: string): IEditFlagInfo | null => {
    // a user deleted while editing comes back as null
    const users = (flag?.users || []).filter(Boolean) as IFlagUser[];

    if (users.length === 0) {
        return null;
    }

    const others = users.filter((user) => user._id !== currentUserId);
    const includesMe = others.length < users.length;
    let state: EditFlagState = 'many';
    let variant: EditFlagVariant;

    if (users.length === 1) {
        state = includesMe ? 'mine' : 'other';
    }

    if (includesMe) {
        if (others.length === 0) {
            variant = 'me';
        } else {
            variant = others.length === 1 ? 'meAndOne' : 'meAndMore';
        }
    } else if (others.length === 1) {
        variant = 'one';
    } else {
        variant = others.length === 2 ? 'two' : 'twoAndMore';
    }

    return {state, variant, includesMe, others};
};

export const hasOtherEditors = (flag: IEditFlag | undefined, currentUserId: string): boolean => {
    const info = describeEditFlag(flag, currentUserId);

    return !!info && info.others.length > 0;
};
