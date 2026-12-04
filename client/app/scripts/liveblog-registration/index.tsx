import React from 'react';
import ReactDOM from 'react-dom';
import { RegisterPage } from './RegisterPage';
import { setLanguage } from '../liveblog-common/i18n';
import { pickLanguage } from '../liveblog-common/i18n/catalogs';

// no user profile here: the `lang` URL param, then the browser languages
setLanguage(pickLanguage([]));

ReactDOM.render(
    <RegisterPage />,
    document.getElementById('registration-root')
);
