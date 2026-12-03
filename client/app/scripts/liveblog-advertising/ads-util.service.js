import {t} from 'liveblog-common/i18n';

export default function adsUtil() {
    return {
        uniqueNameInItems: uniqueNameInItems,
    };

    function uniqueNameInItems(item, existingItems) {
        let invalid = false;

        if (!item || !item.name) {
            // eslint-disable-next-line spaced-comment
            /// Hint after a form field label (e.g. "Name") when it is empty. Not a sentence.
            invalid = t('required');
        }
        if (!invalid) {
            const found = existingItems.find((existingItem) => item.name === existingItem.name &&
                                                (!item._id || item._id !== existingItem._id));

            if (found) {
                // eslint-disable-next-line spaced-comment
                /// Hint after a form field label (e.g. "Name") when it is already used. Not a sentence.
                invalid = t('must be unique');
            }
        }
        return invalid;
    }
}
