'use strict';

const gulp = require('gulp');
const plugins = require('gulp-load-plugins')();
const del = require('del');
const path = require('path');
const nunjucks = require('nunjucks');
const dateFilter = require('nunjucks-date-filter');
const { CLIEngine } = require('eslint');

const { ThemeTemplatesLoader } = require('liveblog-shared-tools');
const { ampifyFilter, addtenFilter, decodeUri, fixXDomainEmbed } = require('./misc/filters');

// import all gulp tasks
const { ampValidate } = require('./tasks/amp');
const { wireDeps, bundleJs, compileLess, doBrowserify } = require('./tasks/assets');
const { indexInject, templateInject, themeReplace } = require('./tasks/injecting');
const { precompileParentTemplates, precompileThemeTemplates } = require('./tasks/templates');
const { SYSTEM_THEMES } = require('./tasks/constants');

const CWD = process.cwd();

// Command-line and default theme options from theme.json.
let theme = {};
const loadThemeJSON = () => {
    theme = require(path.resolve(`${CWD}/theme.json`));
};
loadThemeJSON();

const inputPath = theme.extends ?
  path.resolve(`${CWD}/node_modules/liveblog-${theme.extends}-theme/`) :
  path.resolve(`${CWD}/`);

const { options } = require(path.resolve(`${CWD}/test`));

let argvKey = 0;
let apiHost = "";
let blogId = "";
let protocol = "";
let apiResponse = {
  posts: {
    _items: []
  },
  stickyPosts: {
    _items: []
  }
};
let match = [];

const http = require('http');
const https = require('https');

['--embedUrl', '--apiUrl'].forEach((argName) => {
  if (process.argv.indexOf(argName) !== -1) {
    argvKey = process.argv.indexOf(argName)+1;
  }
});

if (argvKey !== 0) {
  match = process.argv[argvKey]
    .match(/^(http:\/\/|https:\/\/|\/\/)([^\/]+)\/(api\/client_blogs|embed|[^\/]+\/blogs)\/(\w+)/i);
}

if (match.length > 0) {
  [,protocol, apiHost,, blogId] = match;

  const postsEndpoint = `${protocol}${apiHost}/api/client_blogs/${blogId}/posts`;
  const request = protocol === 'http://' ? http : https;

  let query = {
    "query": {
      "filtered": {
        "filter": {
          "and": [
            {"term": {"sticky": true}},
            {"term": {"post_status": "open"}},
            {"not": {"term": {"deleted": true}}}
          ]
        }
      }
    },
    "sort": [
      {
        "_updated": {"order": "desc"}
      }
    ]
  };

  request.get(`${postsEndpoint}?source=${JSON.stringify(query)}`, (response) => {
    let body = '';

    response.on('data', (d) => {
      body += d;
    });
    response.on('end', () => {
      apiResponse.stickyPosts = JSON.parse(body);
    });
  });

  query.query.filtered.filter.and[0].term.sticky = false;
  const { postsPerPage } = options.settings;

  request.get(`${postsEndpoint}?max_results=${postsPerPage}&source=${JSON.stringify(query)}`, (response) => {
    let body = '';

    response.on('data', (d) => {
      body += d;
    });
    response.on('end', () => {
      apiResponse.posts = JSON.parse(body);
    });
  });
}

const themeTemplatersLoader = new ThemeTemplatesLoader(theme);
const nunjucksEnv = new nunjucks.Environment(themeTemplatersLoader);

// Add nunjucks-date-filter and set default date format.
// TODO: get date format from theme settings.
dateFilter.setDefaultFormat('dddd, MMMM Do, YYYY, h:MM:ss A');
nunjucksEnv.addFilter('date', dateFilter);
nunjucksEnv.addFilter('ampify', ampifyFilter);
nunjucksEnv.addFilter('addten', addtenFilter);
nunjucksEnv.addFilter('decode_uri', decodeUri);
nunjucksEnv.addFilter('fix_x_domain_embed', fixXDomainEmbed);


// TODO: add docstrings after merge default theme refactor
const ampSupport = (item) => {
  const itemTypeFilter = (obj) => {
    const supported = ["Scorecard", "Advertisement Local"];
    return supported.indexOf(obj.item['item_type']) !== -1
  }

  if (item['groups'] && item['groups'][1]['refs']) {
    let itemsList = item['groups'][1]['refs']

    // let's extract freetypes and then remove the allowed
    let freetypes = itemsList.filter(x => x.item['group_type'] == "freetype")
    let notSupported = freetypes.filter(itemTypeFilter)

    if (notSupported.length > 0)
        return false;
  }

  return true;
}

nunjucksEnv.addFilter('ampsupport', ampSupport);


// nunjucks options.
nunjucks.env = nunjucksEnv;

const paths = {
  less: 'less/*.less',
  js: ['js/*.js', 'js/*/*.js'],
  jsfile: 'liveblog.js', // Browserify basedir
  cssfile: path.resolve(inputPath, 'liveblog.css'),
  templates: path.resolve(inputPath, 'templates/*.html')
};

// Errors only, like `eslint --quiet`.
gulp.task('lint', (done) => {
  const cli = new CLIEngine();
  const report = cli.executeOnFiles([
    path.resolve(inputPath, 'js/**/*.js'),
    path.resolve(inputPath, 'gulpfile.js')
  ]);
  const errors = CLIEngine.getErrorResults(report.results);

  if (errors.length > 0) {
    process.stdout.write(cli.getFormatter()(errors));
    return done(new Error(`ESLint found ${report.errorCount} error(s)`));
  }
  return done();
});

const cleanCss = () => del(['dist/*.css']);
const cleanJs = () => del(['dist/*.js']);

const precompParentTemplates = precompileParentTemplates(theme, nunjucksEnv);
const precompThemeTemplates = precompileThemeTemplates(theme, nunjucksEnv);
const bundleTemplates = gulp.parallel(precompParentTemplates, precompThemeTemplates);
const browserifyJs = gulp.series(cleanJs, doBrowserify(theme, paths, inputPath));
const bundlejsTask = gulp.series(gulp.parallel(bundleTemplates, browserifyJs), bundleJs(theme));
const lessTask = gulp.series(cleanCss, compileLess(theme, inputPath));

// `less` and `bundlejs` both merge their entry into dist/rev-manifest.json, so they
// must not run at the same time or one entry can be lost.
const assets = gulp.series(lessTask, bundlejsTask);

// Inject API response into template for dev/test purposes.
const extraParams = {apiHost, protocol, blogId};
const injectIndex = indexInject(theme, apiResponse, nunjucksEnv, inputPath, extraParams);

// Inject jinja/nunjucks template for production use.
const injectTemplate = templateInject(theme, inputPath);

// Replace assets paths in theme.json file and reload options.
const replaceTheme = themeReplace(theme, paths, loadThemeJSON);

const startServer = (done) => {
  plugins.connect.server({
    port: 8008,
    root: '.',
    fallback: 'index.html',
    livereload: true
  });
  done();
};

const install = () => {
  if (SYSTEM_THEMES.indexOf(theme.name) === -1)
    plugins.util.log('ATTENTION: Make sure you ran gulp wire-deps before install step');

  return gulp.src([path.resolve(`${CWD}/package.json`)]).pipe(plugins.install());
};

gulp.task('precomp-parent-templates', precompParentTemplates);

gulp.task('precomp-theme-templates', precompThemeTemplates);

gulp.task('browserify', browserifyJs);

gulp.task('bundle-templates', bundleTemplates);

gulp.task('bundlejs', bundlejsTask);

gulp.task('less', lessTask);

// tasks/amp.js does not export `ampValidate`, so this task is a no-op until it does.
gulp.task('amp-validate', ampValidate || ((done) => done()));

gulp.task('index-inject', gulp.series(assets, injectIndex));

gulp.task('template-inject', gulp.series(assets, injectTemplate));

gulp.task('theme-replace', gulp.series(assets, replaceTheme));

gulp.task('server', gulp.series(assets, injectIndex, startServer));

// Watch
gulp.task('watch-static', gulp.series('server', (done) => {
  const rebuild = gulp.series(assets, injectIndex);
  var js = gulp.watch(paths.js, rebuild)
    , less = gulp.watch(paths.less, rebuild)
    , templates = gulp.watch(paths.templates, rebuild);

  [js, less, templates].forEach((el, i) => {
    el.on('error', (e) => {
      console.error(e.toString());
    });
  });
  done();
}));

// Not part of any build: the gulpfile itself only loads once node_modules is installed.
gulp.task('install', install);

gulp.task('wire-deps', wireDeps(theme));

gulp.task('set-production', (done) => {
  process.env.NODE_ENV = "production";
  done();
});

gulp.task('clean-css', cleanCss);

gulp.task('clean-js', cleanJs);

gulp.task('production', gulp.series(assets, gulp.parallel(replaceTheme, injectTemplate)));

gulp.task('default', gulp.series('set-production', 'production'));

// Default build for development
gulp.task('devel', gulp.series(assets, gulp.parallel(replaceTheme, injectIndex)));

module.exports = gulp;
