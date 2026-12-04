// `.po` to `{msgid: translation}`; the `.pot` with `?pseudo` to the dev-only `xx` catalog
const {compilePo, pseudoCatalog} = require('../scripts/i18n/compile');

module.exports = function(content) {
    const strings = this.resourceQuery === '?pseudo' ? pseudoCatalog(content) : compilePo(content).strings;

    return 'module.exports = ' + JSON.stringify(strings) + ';';
};
