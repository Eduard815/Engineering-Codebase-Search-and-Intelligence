# Retrieval benchmark: https://github.com/django/django @ 5.2.1

- Commit: `bc833e8883db4a333a6485d91637b78c85e2b13b`
- Questions: 36
- Embedding model: Qwen/Qwen3-Embedding-0.6B
- Reranker: Alibaba-NLP/gte-reranker-modernbert-base
- Date: 2026-10-06

A question counts as answered at K when one of its expected sources (a specific
function, class or documentation section) is among the first K results.
**File Recall@10** is the lenient version: a result from the right file is enough.
MRR is the mean of 1/rank of the first expected source, 0 when it is missing.
Time is the median for one query, end to end.

## Overall

| Mode | Recall@1 | Recall@5 | Recall@10 | MRR | File Recall@10 | Time |
|---|---:|---:|---:|---:|---:|---:|
| symbol | 41.7% | 41.7% | 47.2% | 0.426 | 47.2% | 16 ms |
| keyword | 8.3% | 36.1% | 44.4% | 0.203 | 63.9% | 5 ms |
| semantic | 38.9% | 63.9% | 80.6% | 0.497 | 91.7% | 89 ms |
| hybrid | 72.2% | 77.8% | 80.6% | 0.745 | 94.4% | 118 ms |
| hybrid + rerank | 66.7% | 86.1% | 86.1% | 0.755 | 94.4% | 431 ms |

## Recall@1 by category

| Category | Questions | symbol | keyword | semantic | hybrid | hybrid + rerank |
|---|---:|---:|---:|---:|---:|---:|
| concept | 15 | 0.0% | 0.0% | 13.3% | 33.3% | 33.3% |
| hard | 7 | 100.0% | 14.3% | 71.4% | 100.0% | 100.0% |
| identifier | 8 | 100.0% | 0.0% | 37.5% | 100.0% | 100.0% |
| named | 6 | 0.0% | 33.3% | 66.7% | 100.0% | 66.7% |

## Recall@10 by category

| Category | Questions | symbol | keyword | semantic | hybrid | hybrid + rerank |
|---|---:|---:|---:|---:|---:|---:|
| concept | 15 | 0.0% | 26.7% | 60.0% | 53.3% | 66.7% |
| hard | 7 | 100.0% | 42.9% | 85.7% | 100.0% | 100.0% |
| identifier | 8 | 100.0% | 50.0% | 100.0% | 100.0% | 100.0% |
| named | 6 | 33.3% | 83.3% | 100.0% | 100.0% | 100.0% |

## Misses: symbol (19 of 36)

- **named-get-or-create**: What does get_or_create do when the object already exists?
  - expected: `django.db.models.query.QuerySet.get_or_create`
  - got: `generic_relations.tests.GenericRelationsTests.test_generic_get_or_create_when_exists`, `generic_relations.tests.GenericRelationsTests.test_generic_get_or_create_when_created`
- **named-login-required**: How does login_required send an anonymous user to the login page?
  - expected: `django.contrib.auth.decorators.login_required`, `django.contrib.auth.decorators.user_passes_test`
  - got: `async.test_async_auth.AsyncAuthTest.test_alogin_without_user_anonymous_request`
- **named-send-mail**: How does send_mail get the connection it sends the message through?
  - expected: `django.core.mail.send_mail`
  - got: no results
- **named-call-command**: How does call_command find the command it has to run?
  - expected: `django.core.management.call_command`
  - got: no results
- **concept-csrf-compare**: Where is the anti-forgery token sent with a form compared with the expected one?
  - expected: `django.middleware.csrf.CsrfViewMiddleware._check_token`, `django.middleware.csrf._does_token_match`
  - got: no results
- **concept-url-matching**: How is the path of an incoming request matched against the configured routes to find the view?
  - expected: `django.urls.resolvers.URLResolver.resolve`, `django.urls.resolvers.URLPattern.resolve`
  - got: no results
- **concept-filter-to-sql**: How does the ORM turn the keyword arguments of a filter into conditions of the SQL query?
  - expected: `django.db.models.sql.query.Query.build_filter`, `django.db.models.sql.query.Query._add_q`, `django.db.models.sql.query.Query.add_q`
  - got: no results
- **concept-detect-model-changes**: How are changes to the models found, so that new migrations can be written for them?
  - expected: `django.db.migrations.autodetector.MigrationAutodetector._detect_changes`, `django.db.migrations.autodetector.MigrationAutodetector.changes`
  - got: no results
- **concept-password-check**: How is a password a user typed checked against the hash stored for them?
  - expected: `django.contrib.auth.hashers.check_password`, `django.contrib.auth.hashers.verify_password`
  - got: `auth_tests.test_handlers.ModWsgiHandlerTestCase.test_check_password_custom_user`
- **concept-form-validation**: How is the data submitted to a form validated and cleaned?
  - expected: `django.forms.forms.BaseForm.full_clean`, `django.forms.forms.BaseForm._clean_fields`, `django.forms.forms.BaseForm.is_valid`
  - got: `forms_tests.field_tests.test_multivaluefield.MultiValueFieldTest.test_form_cleaned_data`
- **concept-session-saved**: Where is the session saved and its cookie set on the response?
  - expected: `django.contrib.sessions.middleware.SessionMiddleware.process_response`
  - got: `sessions_tests.tests.SessionMiddlewareTests.test_empty_session_saved.response_set_session`
- **concept-upload-saved**: How is the content of an uploaded file written to disk?
  - expected: `django.core.files.storage.filesystem.FileSystemStorage._save`, `django.core.files.storage.base.Storage.save`
  - got: `file_uploads.views.file_upload_echo_content`, `file_uploads.views.file_upload_content_type_extra`
- **concept-test-client**: How does the test client make a request without a running server?
  - expected: `django.test.client.Client.request`, `django.test.client.ClientHandler.__call__`, `django.test.client.RequestFactory.request`
  - got: `auth_tests.test_login.TestLogin.test_without_user_authenticated_request`, `auth_tests.test_login.TestLogin.test_without_user_no_request_user`, `test_client_regress.tests.RequestFactoryStateTest.test_request_after_client`
- **concept-template-variable**: How is a variable written in a template looked up in the context when the template is rendered?
  - expected: `django.template.base.Variable.resolve`, `django.template.base.Variable._resolve_lookup`
  - got: no results
- **concept-transaction-exit**: How is a database transaction committed or rolled back when the block it wraps ends?
  - expected: `django.db.transaction.Atomic.__exit__`
  - got: no results
- **concept-signal-dispatch**: How are the functions listening for an event called when the event is sent?
  - expected: `django.dispatch.dispatcher.Signal.send`
  - got: no results
- **concept-pagination**: How is a long list of objects split into pages?
  - expected: `django.core.paginator.Paginator.page`, `django.core.paginator.Paginator.get_page`, `django.core.paginator.Paginator`
  - got: no results
- **concept-admin-search**: How does the admin narrow the list of objects by what was typed into the search box?
  - expected: `django.contrib.admin.options.ModelAdmin.get_search_results`, `django.contrib.admin.views.main.ChangeList.get_queryset`
  - got: no results
- **concept-collectstatic**: How are the static files of all applications gathered into one directory for deployment?
  - expected: `django.contrib.staticfiles.management.commands.collectstatic.Command.collect`, `django.contrib.staticfiles.management.commands.collectstatic.Command.handle`
  - got: no results

## Misses: keyword (20 of 36)

- **id-get-object-or-404**: get_object_or_404
  - expected: `django.shortcuts.get_object_or_404`
  - got: `get_object_or_404.tests.GetObjectOr404Tests`, `get_object_or_404.tests`, `get_object_or_404.models.ArticleManager`
- **id-paginator**: Paginator
  - expected: `django.core.paginator.Paginator`
  - got: `pagination.tests.PaginationTests.test_paginate_misc_classes`, `django.core.paginator.Page.__init__`, `pagination.tests.PaginationTests.check_paginator`
- **id-csrfviewmiddleware**: CsrfViewMiddleware
  - expected: `django.middleware.csrf.CsrfViewMiddleware`
  - got: `django.views.decorators.csrf`, `django.middleware.csrf.CsrfViewMiddleware.csrf_trusted_origins_hosts`, `django.middleware.csrf.CsrfViewMiddleware._reject`
- **id-migrationautodetector**: MigrationAutodetector
  - expected: `django.db.migrations.autodetector.MigrationAutodetector`
  - got: `django.db.migrations.autodetector.MigrationAutodetector.generate_altered_unique_together`, `django.db.migrations.autodetector.MigrationAutodetector.generate_removed_altered_unique_together`, `django.db.migrations.autodetector.MigrationAutodetector.__init__`
- **hard-models-model**: django.db.models.Model
  - expected: `django.db.models.base.Model`
  - got: `field_defaults.models`, `inspectdb.models`, `django.db.models.base`
- **hard-render-to-string-typo**: render_to_strng
  - expected: `django.template.loader.render_to_string`
  - got: `django.contrib.gis.shortcuts.render_to_kml`, `template_loader.tests.TemplateLoaderTests`, `test_utils.tests.AssertTemplateUsedContextManagerTests.test_usage`
- **hard-q**: Q
  - expected: `django.db.models.query_utils.Q`
  - got: no results
- **hard-f**: F
  - expected: `django.db.models.expressions.F`
  - got: no results
- **named-call-command**: How does call_command find the command it has to run?
  - expected: `django.core.management.call_command`
  - got: `migrations.test_commands.MigrateTests.test_migrate_initial_false`, `migrations.test_commands.MigrateTests.test_migrate_fake_initial`, `django.core.management.commands.testserver.Command.handle`
- **concept-csrf-compare**: Where is the anti-forgery token sent with a form compared with the expected one?
  - expected: `django.middleware.csrf.CsrfViewMiddleware._check_token`, `django.middleware.csrf._does_token_match`
  - got: `django.template.defaulttags.do_with`, `django.templatetags.i18n.do_block_translate`, `auth_tests.test_forms.PasswordResetFormTest.assertEmailMessageSent`
- **concept-url-matching**: How is the path of an incoming request matched against the configured routes to find the view?
  - expected: `django.urls.resolvers.URLResolver.resolve`, `django.urls.resolvers.URLPattern.resolve`
  - got: `django.contrib.staticfiles.finders.AppDirectoriesFinder.find_in_app`, `django.contrib.staticfiles.finders.FileSystemFinder.find`, `django.contrib.admindocs.middleware.XViewMiddleware.process_view`
- **concept-filter-to-sql**: How does the ORM turn the keyword arguments of a filter into conditions of the SQL query?
  - expected: `django.db.models.sql.query.Query.build_filter`, `django.db.models.sql.query.Query._add_q`, `django.db.models.sql.query.Query.add_q`
  - got: `django.db.models.sql.query.Query.split_exclude`, `django.db.models.sql.constants`, `null_queries.tests.NullQueriesTests.test_none_as_null`
- **concept-password-check**: How is a password a user typed checked against the hash stored for them?
  - expected: `django.contrib.auth.hashers.check_password`, `django.contrib.auth.hashers.verify_password`
  - got: `django.contrib.auth.forms.UserChangeForm`, `django.contrib.auth.update_session_auth_hash`, `django.contrib.auth.tokens.PasswordResetTokenGenerator._make_hash_value`
- **concept-upload-saved**: How is the content of an uploaded file written to disk?
  - expected: `django.core.files.storage.filesystem.FileSystemStorage._save`, `django.core.files.storage.base.Storage.save`
  - got: `django.core.files.uploadedfile.TemporaryUploadedFile`, `forms_tests.field_tests.test_filefield.FileFieldTest.test_filefield_changed`, `file_storage.tests.FileFieldStorageTests.test_file_truncation`
- **concept-test-client**: How does the test client make a request without a running server?
  - expected: `django.test.client.Client.request`, `django.test.client.ClientHandler.__call__`, `django.test.client.RequestFactory.request`
  - got: `django.test.testcases.LiveServerThread._create_server`, `django.core.servers.basehttp.run`, `django.db.backends.postgresql.base.ServerSideCursor`
- **concept-template-variable**: How is a variable written in a template looked up in the context when the template is rendered?
  - expected: `django.template.base.Variable.resolve`, `django.template.base.Variable._resolve_lookup`
  - got: `django.template.base`, `django.template.defaulttags.CycleNode.render`, `django.template.context.RenderContext`
- **concept-signal-dispatch**: How are the functions listening for an event called when the event is sent?
  - expected: `django.dispatch.dispatcher.Signal.send`
  - got: `django.apps.registry.Apps.__init__`, `django.db.models.fields.files.ImageFileDescriptor.__set__`, `apps.tests.AppsTests.test_ready`
- **concept-pagination**: How is a long list of objects split into pages?
  - expected: `django.core.paginator.Paginator.page`, `django.core.paginator.Paginator.get_page`, `django.core.paginator.Paginator`
  - got: `multiple_database.tests.RouterTestCase.test_database_routing`, `conf`, `conf`
- **concept-admin-search**: How does the admin narrow the list of objects by what was typed into the search box?
  - expected: `django.contrib.admin.options.ModelAdmin.get_search_results`, `django.contrib.admin.views.main.ChangeList.get_queryset`
  - got: `admin_widgets.tests.HorizontalVerticalFilterSeleniumTests.test_filter`, `django.template.defaulttags.regroup`, `admin_widgets.tests.HorizontalVerticalFilterSeleniumTests.test_filter`
- **concept-collectstatic**: How are the static files of all applications gathered into one directory for deployment?
  - expected: `django.contrib.staticfiles.management.commands.collectstatic.Command.collect`, `django.contrib.staticfiles.management.commands.collectstatic.Command.handle`
  - got: `django.core.management.commands.makemessages.Command`, `django.conf.global_settings`, `conf`

## Misses: semantic (7 of 36)

- **hard-render-to-string-typo**: render_to_strng
  - expected: `django.template.loader.render_to_string`
  - got: `django.db.migrations.writer.OperationWriter.render`, `django.utils.safestring.SafeString.__str__`, `django.template.base.Node.render`
- **concept-url-matching**: How is the path of an incoming request matched against the configured routes to find the view?
  - expected: `django.urls.resolvers.URLResolver.resolve`, `django.urls.resolvers.URLPattern.resolve`
  - got: `django.core.handlers.base.BaseHandler.resolve_request`, `urlpatterns_reverse.views.pass_resolver_match_view`, `django.contrib.admin.sites.AdminSite.catch_all_view`
- **concept-detect-model-changes**: How are changes to the models found, so that new migrations can be written for them?
  - expected: `django.db.migrations.autodetector.MigrationAutodetector._detect_changes`, `django.db.migrations.autodetector.MigrationAutodetector.changes`
  - got: `django.db.backends.base.introspection.BaseDatabaseIntrospection.get_migratable_models`, `django.db.utils.ConnectionRouter.get_migratable_models`, `migrations.test_autodetector.AutodetectorTests.test_renamed_referenced_m2m_model_case`
- **concept-upload-saved**: How is the content of an uploaded file written to disk?
  - expected: `django.core.files.storage.filesystem.FileSystemStorage._save`, `django.core.files.storage.base.Storage.save`
  - got: `django.core.files.uploadedfile.TemporaryUploadedFile`, `django.core.files.base.ContentFile.write`, `django.core.files.uploadedfile.SimpleUploadedFile.__init__`
- **concept-test-client**: How does the test client make a request without a running server?
  - expected: `django.test.client.Client.request`, `django.test.client.ClientHandler.__call__`, `django.test.client.RequestFactory.request`
  - got: `test_client.tests`, `django.test.client.Client`, `test_client.tests.ClientTest.test_insecure`
- **concept-admin-search**: How does the admin narrow the list of objects by what was typed into the search box?
  - expected: `django.contrib.admin.options.ModelAdmin.get_search_results`, `django.contrib.admin.views.main.ChangeList.get_queryset`
  - got: `django.contrib.admin.views.main.ChangeList.get_results`, `django.contrib.admin.templatetags.admin_list.search_form`, `admin_views.admin.PluggableSearchPersonAdmin.get_search_results`
- **concept-collectstatic**: How are the static files of all applications gathered into one directory for deployment?
  - expected: `django.contrib.staticfiles.management.commands.collectstatic.Command.collect`, `django.contrib.staticfiles.management.commands.collectstatic.Command.handle`
  - got: `django.contrib.staticfiles.finders.AppDirectoriesFinder`, `staticfiles_tests.cases.TestDefaults.test_app_files`, `django.contrib.staticfiles.management.commands.collectstatic`

## Misses: hybrid (7 of 36)

- **concept-csrf-compare**: Where is the anti-forgery token sent with a form compared with the expected one?
  - expected: `django.middleware.csrf.CsrfViewMiddleware._check_token`, `django.middleware.csrf._does_token_match`
  - got: `csrf_tests.tests.CsrfViewMiddlewareTestMixin._check_bad_or_missing_token`, `django.middleware.csrf.get_token`, `django.middleware.csrf.CsrfViewMiddleware.process_request`
- **concept-url-matching**: How is the path of an incoming request matched against the configured routes to find the view?
  - expected: `django.urls.resolvers.URLResolver.resolve`, `django.urls.resolvers.URLPattern.resolve`
  - got: `django.contrib.admindocs.middleware.XViewMiddleware.process_view`, `django.core.handlers.base.BaseHandler.resolve_request`, `urlpatterns_reverse.views.pass_resolver_match_view`
- **concept-detect-model-changes**: How are changes to the models found, so that new migrations can be written for them?
  - expected: `django.db.migrations.autodetector.MigrationAutodetector._detect_changes`, `django.db.migrations.autodetector.MigrationAutodetector.changes`
  - got: `django.db.migrations.autodetector.MigrationAutodetector`, `django.db.backends.base.introspection.BaseDatabaseIntrospection.get_migratable_models`, `django.db.utils.ConnectionRouter.get_migratable_models`
- **concept-upload-saved**: How is the content of an uploaded file written to disk?
  - expected: `django.core.files.storage.filesystem.FileSystemStorage._save`, `django.core.files.storage.base.Storage.save`
  - got: `django.core.files.uploadedfile.TemporaryUploadedFile`, `django.core.files.uploadedfile.UploadedFile`, `django.core.files.uploadedfile.InMemoryUploadedFile`
- **concept-test-client**: How does the test client make a request without a running server?
  - expected: `django.test.client.Client.request`, `django.test.client.ClientHandler.__call__`, `django.test.client.RequestFactory.request`
  - got: `test_client.tests`, `django.test.testcases.LiveServerThread._create_server`, `django.test.testcases.LiveServerTestCase`
- **concept-admin-search**: How does the admin narrow the list of objects by what was typed into the search box?
  - expected: `django.contrib.admin.options.ModelAdmin.get_search_results`, `django.contrib.admin.views.main.ChangeList.get_queryset`
  - got: `django.contrib.admin.views.main.ChangeList.get_results`, `django.contrib.admin.templatetags.admin_list.search_form`, `admin_views.admin.PluggableSearchPersonAdmin.get_search_results`
- **concept-collectstatic**: How are the static files of all applications gathered into one directory for deployment?
  - expected: `django.contrib.staticfiles.management.commands.collectstatic.Command.collect`, `django.contrib.staticfiles.management.commands.collectstatic.Command.handle`
  - got: `django.contrib.staticfiles.finders.AppDirectoriesFinder`, `django.views.static.directory_index`, `django.contrib.staticfiles.handlers.StaticFilesHandler`

## Misses: hybrid + rerank (5 of 36)

- **concept-url-matching**: How is the path of an incoming request matched against the configured routes to find the view?
  - expected: `django.urls.resolvers.URLResolver.resolve`, `django.urls.resolvers.URLPattern.resolve`
  - got: `django.core.handlers.base.BaseHandler.resolve_request`, `django.urls.conf._path`, `django.contrib.admindocs.middleware`
- **concept-detect-model-changes**: How are changes to the models found, so that new migrations can be written for them?
  - expected: `django.db.migrations.autodetector.MigrationAutodetector._detect_changes`, `django.db.migrations.autodetector.MigrationAutodetector.changes`
  - got: `migrations.test_autodetector.AutodetectorTests.test_new_model`, `django.db.migrations.autodetector.MigrationAutodetector.generate_renamed_models`, `django.db.migrations.autodetector.MigrationAutodetector.generate_altered_options`
- **concept-password-check**: How is a password a user typed checked against the hash stored for them?
  - expected: `django.contrib.auth.hashers.check_password`, `django.contrib.auth.hashers.verify_password`
  - got: `django.contrib.auth.base_user.AbstractBaseUser.check_password`, `django.contrib.auth.hashers.BasePasswordHasher.verify`, `auth_tests.test_hashers.TestUtilsHashPass.test_bcrypt_sha256`
- **concept-form-validation**: How is the data submitted to a form validated and cleaned?
  - expected: `django.forms.forms.BaseForm.full_clean`, `django.forms.forms.BaseForm._clean_fields`, `django.forms.forms.BaseForm.is_valid`
  - got: `forms_tests.field_tests.test_multivaluefield.MultiValueFieldTest.test_form_cleaned_data`, `forms_tests.tests.test_forms.FormsTestCase.test_accessing_clean`, `test_utils.tests.TestForm.clean`
- **concept-collectstatic**: How are the static files of all applications gathered into one directory for deployment?
  - expected: `django.contrib.staticfiles.management.commands.collectstatic.Command.collect`, `django.contrib.staticfiles.management.commands.collectstatic.Command.handle`
  - got: `django.contrib.staticfiles.finders.AppDirectoriesFinder`, `staticfiles_tests.test_liveserver.StaticLiveServerView.test_collectstatic_emulation`, `staticfiles_tests.cases.TestDefaults.test_app_files`
