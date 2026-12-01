# Docker smoke test results

Written by deployment/scripts/smoke.ps1 (task 56.4). Each run appends a dated section below. Earlier sections are never overwritten.

## Run 2026-12-01 11:48:30

- OS: Microsoft Windows NT 10.0.26300.0
- Docker: unknown
- Compose: unknown
- Profiles: default (backend, qdrant)
- Commands:
  - `docker version`

| Step | Result | Detail |
|---|---|---|
| 1 docker version | FAIL | Docker is missing or the engine is not running. Install and start Docker Desktop, then follow the manual steps in deployment\README.md (docker compose config, run alembic upgrade head, docker compose up -d, GET /api/health). |
| 6 compose down | NOT TESTABLE | The stack was never started, so there was nothing to bring down. |


## Run 2026-12-01 14:21:06

- OS: Microsoft Windows NT 10.0.26300.0
- Docker: 29.2.1
- Compose: 5.0.2
- Profiles: default (backend, qdrant)
- Commands:
  - `docker version`
  - `docker compose  config --format json`
  - `docker compose run --rm backend alembic upgrade head`

| Step | Result | Detail |
|---|---|---|
| 1 docker version | PASS | server 29.2.1, compose 5.0.2 |
| 2 compose config | PASS | exit 0; loopback-only ports: backend:127.0.0.1:8000, qdrant:127.0.0.1:6333 |
| 3 compose up | FAIL | alembic upgrade head exited 1:  Network documind_default Creating   Network documind_default Created   Volume documind_model_cache Creating   Volume documind_model_cache Created   Volume documind_documind_data Creating   Volume documind_documind_data Created   Container documind-backend-run-8ee88b10f399 Creating   Container documind-backend-run-8ee88b10f399 Created  Traceback (most recent call last):   File "/usr/local/bin/alembic", line 8, in <module>     sys.exit(main())              ^^^^^^   File "/usr/local/lib/python3.11/site-packages/alembic/config.py", line 1039, in main     CommandLine(prog=prog).main(argv=argv)   File "/usr/local/lib/python3.11/site-packages/alembic/config.py", line 1029, in main     self.run_cmd(cfg, options)   File "/usr/local/lib/python3.11/site-packages/alembic/config.py", line 963, in run_cmd     fn(   File "/usr/local/lib/python3.11/site-packages/alembic/command.py", line 487, in upgrade     script.run_env()   File "/usr/local/lib/python3.11/site-packages/alembic/script/base.py", line 550, in run_env     util.load_python_file(self.dir, "env.py")   File "/usr/local/lib/python3.11/site-packages/alembic/util/pyfiles.py", line 114, in load_python_file     module = load_module_py(module_id, path)              ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^   File "/usr/local/lib/python3.11/site-packages/alembic/util/pyfiles.py", line 132, in load_module_py     spec.loader.exec_module(module)  # type: ignore     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^   File "<frozen importlib._bootstrap_external>", line 940, in exec_module   File "<frozen importlib._bootstrap>", line 241, in _call_with_frames_removed   File "/app/app/db/migrations/env.py", line 79, in <module>     run_migrations_online()   File "/app/app/db/migrations/env.py", line 64, in run_migrations_online     url, timeout = _url_and_timeout()                    ^^^^^^^^^^^^^^^^^^   File "/app/app/db/migrations/env.py", line 42, in _url_and_timeout     s = get_settings()         ^^^^^^^^^^^^^^   File "/app/app/config.py", line 164, in get_settings     return Settings()            ^^^^^^^^^^   File "/usr/local/lib/python3.11/site-packages/pydantic_settings/main.py", line 292, in __init__     super().__init__(**__pydantic_self__.__class__._settings_build_values(sources, init_kwargs))   File "/usr/local/lib/python3.11/site-packages/pydantic/main.py", line 280, in __init__     validated_self = self.__pydantic_validator__.validate_python(data, self_instance=self)                      ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ pydantic_core._pydantic_core.ValidationError: 1 validation error for Settings OLLAMA_MODEL   Field required [type=missing, input_value={'DATABASE_URL': 'sqlite:... 'OFFLINE_MODE': 'true'}, input_type=dict]     For further information visit https://errors.pydantic.dev/2.14/v/missing System.Management.Automation.RemoteException |
| 6 compose down | NOT TESTABLE | The stack was never started, so there was nothing to bring down. |


## Run 2026-12-01 14:22:20

- OS: Microsoft Windows NT 10.0.26300.0
- Docker: 29.2.1
- Compose: 5.0.2
- Profiles: default (backend, qdrant)
- Commands:
  - `docker version`
  - `docker compose  config --format json`
  - `docker compose run --rm backend alembic upgrade head`
  - `docker compose  up -d`
  - `docker compose  down`

| Step | Result | Detail |
|---|---|---|
| 1 docker version | PASS | server 29.2.1, compose 5.0.2 |
| 2 compose config | PASS | exit 0; loopback-only ports: backend:127.0.0.1:8000, qdrant:127.0.0.1:6333 |
| 3 compose up | FAIL | docker compose up -d exited 1:  Image qdrant/qdrant:v1.20.2 Pulling   4f4fb700ef54 Pulling fs layer   b52a3a73fb65 Pulling fs layer   6cc95ea4516c Pulling fs layer   297867d89bc3 Pulling fs layer   46cf9faa58b0 Pulling fs layer   4f4fb700ef54 Pulling fs layer   4f4fb700ef54 Pulling fs layer   a89875a79b19 Pulling fs layer   c8f68a15acba Pulling fs layer   37fb86c2a767 Pulling fs layer   4f4fb700ef54 Pulling fs layer   4f4fb700ef54 Pulling fs layer   4f4fb700ef54 Pulling fs layer   4f4fb700ef54 Already exists   4f4fb700ef54 Pull complete   37fb86c2a767 Downloading [=>                                                 ]  1.049MB/29.86MB  37fb86c2a767 Downloading [=>                                                 ]  1.049MB/29.86MB  37fb86c2a767 Downloading [===>                                               ]  2.097MB/29.86MB  297867d89bc3 Downloading [=>                                                 ]  1.049MB/36.38MB  a89875a79b19 Download complete   6cc95ea4516c Download complete   44136fa355b3 Download complete   37fb86c2a767 Downloading [===>                                               ]  2.097MB/29.86MB  297867d89bc3 Downloading [=>                                                 ]  1.049MB/36.38MB  37fb86c2a767 Downloading [=====>                                             ]  3.146MB/29.86MB  297867d89bc3 Downloading [=>                                                 ]  1.049MB/36.38MB  c8f68a15acba Download complete   37fb86c2a767 Downloading [=====>                                             ]  3.146MB/29.86MB  297867d89bc3 Downloading [=>                                                 ]  1.049MB/36.38MB  297867d89bc3 Downloading [==>                                                ]  2.097MB/36.38MB  37fb86c2a767 Downloading [=======>                                           ]  4.194MB/29.86MB  37fb86c2a767 Downloading [=======>                                           ]  4.194MB/29.86MB  297867d89bc3 Downloading [==>                                                ]  2.097MB/36.38MB  297867d89bc3 Downloading [====>                                              ]  3.146MB/36.38MB  1772038019e7 Download complete   37fb86c2a767 Downloading [========>                                          ]  5.243MB/29.86MB  37fb86c2a767 Downloading [========>                                          ]  5.243MB/29.86MB  297867d89bc3 Downloading [====>                                              ]  3.146MB/36.38MB  297867d89bc3 Downloading [====>                                              ]  3.146MB/36.38MB  37fb86c2a767 Downloading [========>                                          ]  5.243MB/29.86MB  37fb86c2a767 Downloading [========>                                          ]  5.243MB/29.86MB  297867d89bc3 Downloading [====>                                              ]  3.146MB/36.38MB  37fb86c2a767 Downloading [========>                                          ]  5.243MB/29.86MB  297867d89bc3 Downloading [====>                                              ]  3.146MB/36.38MB  37fb86c2a767 Downloading [==========>                                        ]  6.291MB/29.86MB  b52a3a73fb65 Download complete   297867d89bc3 Downloading [=====>                                             ]  4.194MB/36.38MB  37fb86c2a767 Downloading [==========>                                        ]  6.291MB/29.86MB  297867d89bc3 Downloading [=====>                                             ]  4.194MB/36.38MB  37fb86c2a767 Downloading [==========>                                        ]  6.291MB/29.86MB  297867d89bc3 Downloading [=====>                                             ]  4.194MB/36.38MB  37fb86c2a767 Downloading [============>                                      ]   7.34MB/29.86MB  297867d89bc3 Downloading [=======>                                           ]  5.243MB/36.38MB  37fb86c2a767 Downloading [============>                                      ]   7.34MB/29.86MB  297867d89bc3 Downloading [=======>                                           ]  5.243MB/36.38MB  37fb86c2a767 Downloading [============>                                      ]   7.34MB/29.86MB  297867d89bc3 Downloading [=======>                                           ]  5.243MB/36.38MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  37fb86c2a767 Downloading [==============>                                    ]  8.389MB/29.86MB  297867d89bc3 Downloading [=======>                                           ]  5.243MB/36.38MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  37fb86c2a767 Downloading [==============>                                    ]  8.389MB/29.86MB  297867d89bc3 Downloading [========>                                          ]  6.291MB/36.38MB  37fb86c2a767 Downloading [==============>                                    ]  8.389MB/29.86MB  297867d89bc3 Downloading [========>                                          ]  6.291MB/36.38MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  297867d89bc3 Downloading [==========>                                        ]   7.34MB/36.38MB  11144065e63d Downloading [============>                                      ]  1.049MB/4.313MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  37fb86c2a767 Downloading [===============>                                   ]  9.437MB/29.86MB  11144065e63d Downloading [============>                                      ]  1.049MB/4.313MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  37fb86c2a767 Downloading [===============>                                   ]  9.437MB/29.86MB  297867d89bc3 Downloading [==========>                                        ]   7.34MB/36.38MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  37fb86c2a767 Downloading [===============>                                   ]  9.437MB/29.86MB  297867d89bc3 Downloading [==========>                                        ]   7.34MB/36.38MB  11144065e63d Downloading [============>                                      ]  1.049MB/4.313MB  11144065e63d Downloading [========================>                          ]  2.097MB/4.313MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  37fb86c2a767 Downloading [===============>                                   ]  9.437MB/29.86MB  297867d89bc3 Downloading [==========>                                        ]   7.34MB/36.38MB  11144065e63d Downloading [========================>                          ]  2.097MB/4.313MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  37fb86c2a767 Downloading [===============>                                   ]  9.437MB/29.86MB  297867d89bc3 Downloading [===========>                                       ]  8.389MB/36.38MB  11144065e63d Downloading [========================>                          ]  2.097MB/4.313MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  37fb86c2a767 Downloading [===============>                                   ]  9.437MB/29.86MB  297867d89bc3 Downloading [===========>                                       ]  8.389MB/36.38MB  11144065e63d Downloading [========================>                          ]  2.097MB/4.313MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  37fb86c2a767 Downloading [===============>                                   ]  9.437MB/29.86MB  297867d89bc3 Downloading [===========>                                       ]  8.389MB/36.38MB  11144065e63d Downloading [========================>                          ]  2.097MB/4.313MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  37fb86c2a767 Downloading [=================>                                 ]  10.49MB/29.86MB  297867d89bc3 Downloading [===========>                                       ]  8.389MB/36.38MB  297867d89bc3 Downloading [============>                                      ]  9.437MB/36.38MB  11144065e63d Downloading [====================================>              ]  3.146MB/4.313MB  46cf9faa58b0 Downloading [=======>                                           ]  1.049MB/7.114MB  37fb86c2a767 Downloading [=================>                                 ]  10.49MB/29.86MB  11144065e63d Download complete   46cf9faa58b0 Downloading [==============>                                    ]  2.097MB/7.114MB  37fb86c2a767 Downloading [=================>                                 ]  10.49MB/29.86MB  297867d89bc3 Downloading [============>                                      ]  9.437MB/36.38MB  37fb86c2a767 Downloading [=================>                                 ]  10.49MB/29.86MB  297867d89bc3 Downloading [============>                                      ]  9.437MB/36.38MB  46cf9faa58b0 Downloading [==============>                                    ]  2.097MB/7.114MB  46cf9faa58b0 Downloading [==============>                                    ]  2.097MB/7.114MB  37fb86c2a767 Downloading [===================>                               ]  11.53MB/29.86MB  297867d89bc3 Downloading [============>                                      ]  9.437MB/36.38MB  37fb86c2a767 Downloading [===================>                               ]  11.53MB/29.86MB  297867d89bc3 Downloading [==============>                                    ]  10.49MB/36.38MB  46cf9faa58b0 Downloading [==============>                                    ]  2.097MB/7.114MB  37fb86c2a767 Downloading [===================>                               ]  11.53MB/29.86MB  297867d89bc3 Downloading [==============>                                    ]  10.49MB/36.38MB  46cf9faa58b0 Downloading [==============>                                    ]  2.097MB/7.114MB  37fb86c2a767 Downloading [===================>                               ]  11.53MB/29.86MB  297867d89bc3 Downloading [==============>                                    ]  10.49MB/36.38MB  46cf9faa58b0 Downloading [==============>                                    ]  2.097MB/7.114MB  46cf9faa58b0 Downloading [==============>                                    ]  2.097MB/7.114MB  37fb86c2a767 Downloading [===================>                               ]  11.53MB/29.86MB  297867d89bc3 Downloading [===============>                                   ]  11.53MB/36.38MB  297867d89bc3 Downloading [===============>                                   ]  11.53MB/36.38MB  46cf9faa58b0 Downloading [==============>                                    ]  2.097MB/7.114MB  37fb86c2a767 Downloading [=====================>                             ]  12.58MB/29.86MB  46cf9faa58b0 Downloading [==============>                                    ]  2.097MB/7.114MB  37fb86c2a767 Downloading [=====================>                             ]  12.58MB/29.86MB  297867d89bc3 Downloading [=================>                                 ]  12.58MB/36.38MB  297867d89bc3 Downloading [=================>                                 ]  12.58MB/36.38MB  46cf9faa58b0 Downloading [==============>                                    ]  2.097MB/7.114MB  37fb86c2a767 Downloading [=====================>                             ]  12.58MB/29.86MB  37fb86c2a767 Downloading [=====================>                             ]  12.58MB/29.86MB  297867d89bc3 Downloading [=================>                                 ]  12.58MB/36.38MB  46cf9faa58b0 Downloading [======================>                            ]  3.146MB/7.114MB  46cf9faa58b0 Downloading [======================>                            ]  3.146MB/7.114MB  37fb86c2a767 Downloading [======================>                            ]  13.63MB/29.86MB  297867d89bc3 Downloading [==================>                                ]  13.63MB/36.38MB  37fb86c2a767 Downloading [======================>                            ]  13.63MB/29.86MB  297867d89bc3 Downloading [====================>                              ]  14.68MB/36.38MB  46cf9faa58b0 Downloading [======================>                            ]  3.146MB/7.114MB  46cf9faa58b0 Downloading [======================>                            ]  3.146MB/7.114MB  37fb86c2a767 Downloading [======================>                            ]  13.63MB/29.86MB  297867d89bc3 Downloading [====================>                              ]  14.68MB/36.38MB  37fb86c2a767 Downloading [========================>                          ]  14.68MB/29.86MB  297867d89bc3 Downloading [=====================>                             ]  15.73MB/36.38MB  46cf9faa58b0 Downloading [======================>                            ]  3.146MB/7.114MB  37fb86c2a767 Downloading [========================>                          ]  14.68MB/29.86MB  297867d89bc3 Downloading [=====================>                             ]  15.73MB/36.38MB  46cf9faa58b0 Downloading [======================>                            ]  3.146MB/7.114MB  37fb86c2a767 Downloading [========================>                          ]  14.68MB/29.86MB  297867d89bc3 Downloading [=====================>                             ]  15.73MB/36.38MB  46cf9faa58b0 Downloading [======================>                            ]  3.146MB/7.114MB  46cf9faa58b0 Downloading [=============================>                     ]  4.194MB/7.114MB  37fb86c2a767 Downloading [==========================>                        ]  15.73MB/29.86MB  297867d89bc3 Downloading [=======================>                           ]  16.78MB/36.38MB  37fb86c2a767 Downloading [==========================>                        ]  15.73MB/29.86MB  297867d89bc3 Downloading [=======================>                           ]  16.78MB/36.38MB  46cf9faa58b0 Downloading [=============================>                     ]  4.194MB/7.114MB  297867d89bc3 Downloading [========================>                          ]  17.83MB/36.38MB  46cf9faa58b0 Downloading [=============================>                     ]  4.194MB/7.114MB  37fb86c2a767 Downloading [==========================>                        ]  15.73MB/29.86MB  37fb86c2a767 Downloading [==========================>                        ]  15.73MB/29.86MB  297867d89bc3 Downloading [=========================>                         ]  18.87MB/36.38MB  46cf9faa58b0 Downloading [=============================>                     ]  4.194MB/7.114MB  46cf9faa58b0 Downloading [=============================>                     ]  4.194MB/7.114MB  37fb86c2a767 Downloading [============================>                      ]  16.78MB/29.86MB  297867d89bc3 Downloading [=========================>                         ]  18.87MB/36.38MB  37fb86c2a767 Downloading [============================>                      ]  16.78MB/29.86MB  297867d89bc3 Downloading [===========================>                       ]  19.92MB/36.38MB  46cf9faa58b0 Downloading [=============================>                     ]  4.194MB/7.114MB  46cf9faa58b0 Downloading [=============================>                     ]  4.194MB/7.114MB  37fb86c2a767 Downloading [============================>                      ]  16.78MB/29.86MB  297867d89bc3 Downloading [===========================>                       ]  19.92MB/36.38MB  46cf9faa58b0 Downloading [====================================>              ]  5.243MB/7.114MB  37fb86c2a767 Downloading [=============================>                     ]  17.83MB/29.86MB  297867d89bc3 Downloading [============================>                      ]  20.97MB/36.38MB  37fb86c2a767 Downloading [=============================>                     ]  17.83MB/29.86MB  297867d89bc3 Downloading [==============================>                    ]  22.02MB/36.38MB  46cf9faa58b0 Downloading [====================================>              ]  5.243MB/7.114MB  46cf9faa58b0 Downloading [====================================>              ]  5.243MB/7.114MB  37fb86c2a767 Downloading [=============================>                     ]  17.83MB/29.86MB  297867d89bc3 Downloading [==============================>                    ]  22.02MB/36.38MB  46cf9faa58b0 Downloading [====================================>              ]  5.243MB/7.114MB  37fb86c2a767 Downloading [=============================>                     ]  17.83MB/29.86MB  297867d89bc3 Downloading [==============================>                    ]  22.02MB/36.38MB  46cf9faa58b0 Downloading [====================================>              ]  5.243MB/7.114MB  37fb86c2a767 Downloading [=============================>                     ]  17.83MB/29.86MB  297867d89bc3 Downloading [===============================>                   ]  23.07MB/36.38MB  37fb86c2a767 Downloading [===============================>                   ]  18.87MB/29.86MB  297867d89bc3 Downloading [=================================>                 ]  24.12MB/36.38MB  46cf9faa58b0 Downloading [====================================>              ]  5.243MB/7.114MB  46cf9faa58b0 Downloading [====================================>              ]  5.243MB/7.114MB  37fb86c2a767 Downloading [===============================>                   ]  18.87MB/29.86MB  297867d89bc3 Downloading [=================================>                 ]  24.12MB/36.38MB  37fb86c2a767 Downloading [===============================>                   ]  18.87MB/29.86MB  297867d89bc3 Downloading [==================================>                ]  25.17MB/36.38MB  46cf9faa58b0 Downloading [============================================>      ]  6.291MB/7.114MB  46cf9faa58b0 Downloading [============================================>      ]  6.291MB/7.114MB  37fb86c2a767 Downloading [================================>                  ]  19.32MB/29.86MB  297867d89bc3 Downloading [====================================>              ]  26.21MB/36.38MB  37fb86c2a767 Downloading [=================================>                 ]  19.92MB/29.86MB  297867d89bc3 Downloading [====================================>              ]  26.21MB/36.38MB  46cf9faa58b0 Downloading [============================================>      ]  6.291MB/7.114MB  37fb86c2a767 Downloading [=================================>                 ]  19.92MB/29.86MB  297867d89bc3 Downloading [=====================================>             ]  27.26MB/36.38MB  46cf9faa58b0 Downloading [============================================>      ]  6.291MB/7.114MB  37fb86c2a767 Downloading [===================================>               ]  20.97MB/29.86MB  297867d89bc3 Downloading [======================================>            ]  28.31MB/36.38MB  46cf9faa58b0 Downloading [==================================================>]  7.114MB/7.114MB  37fb86c2a767 Downloading [===================================>               ]  20.97MB/29.86MB  297867d89bc3 Downloading [========================================>          ]  29.36MB/36.38MB  46cf9faa58b0 Download complete   37fb86c2a767 Downloading [===================================>               ]  20.97MB/29.86MB  297867d89bc3 Downloading [========================================>          ]  29.36MB/36.38MB  37fb86c2a767 Downloading [===================================>               ]  20.97MB/29.86MB  297867d89bc3 Downloading [=========================================>         ]  30.41MB/36.38MB  37fb86c2a767 Downloading [====================================>              ]  22.02MB/29.86MB  297867d89bc3 Downloading [===========================================>       ]  31.46MB/36.38MB  37fb86c2a767 Downloading [====================================>              ]  22.02MB/29.86MB  297867d89bc3 Downloading [============================================>      ]  32.51MB/36.38MB  37fb86c2a767 Downloading [====================================>              ]  22.02MB/29.86MB  297867d89bc3 Downloading [==============================================>    ]  33.55MB/36.38MB  37fb86c2a767 Downloading [======================================>            ]  23.07MB/29.86MB  297867d89bc3 Downloading [==============================================>    ]  33.55MB/36.38MB  297867d89bc3 Downloading [==============================================>    ]  33.55MB/36.38MB  37fb86c2a767 Downloading [======================================>            ]  23.07MB/29.86MB  37fb86c2a767 Downloading [======================================>            ]  23.07MB/29.86MB  297867d89bc3 Downloading [=================================================> ]  35.65MB/36.38MB  37fb86c2a767 Downloading [======================================>            ]  23.07MB/29.86MB  297867d89bc3 Download complete   37fb86c2a767 Downloading [========================================>          ]  24.12MB/29.86MB  37fb86c2a767 Downloading [========================================>          ]  24.12MB/29.86MB  37fb86c2a767 Downloading [==========================================>        ]  25.17MB/29.86MB  37fb86c2a767 Downloading [==========================================>        ]  25.17MB/29.86MB  37fb86c2a767 Downloading [===========================================>       ]  26.21MB/29.86MB  37fb86c2a767 Downloading [=============================================>     ]  27.26MB/29.86MB  37fb86c2a767 Downloading [=============================================>     ]  27.26MB/29.86MB  37fb86c2a767 Downloading [===============================================>   ]  28.31MB/29.86MB  37fb86c2a767 Downloading [===============================================>   ]  28.31MB/29.86MB  37fb86c2a767 Downloading [==================================================>]  29.86MB/29.86MB  37fb86c2a767 Download complete   37fb86c2a767 Extracting 1 s  37fb86c2a767 Extracting 1 s  37fb86c2a767 Extracting 1 s  37fb86c2a767 Extracting 1 s  37fb86c2a767 Extracting 1 s  37fb86c2a767 Extracting 1 s  b52a3a73fb65 Extracting 1 s  37fb86c2a767 Pull complete   b52a3a73fb65 Pull complete   297867d89bc3 Extracting 1 s  297867d89bc3 Extracting 1 s  297867d89bc3 Extracting 1 s  297867d89bc3 Extracting 1 s  297867d89bc3 Extracting 1 s  a89875a79b19 Pull complete   6cc95ea4516c Extracting 1 s  c8f68a15acba Pull complete   297867d89bc3 Pull complete   6cc95ea4516c Pull complete   46cf9faa58b0 Extracting 1 s  46cf9faa58b0 Pull complete   Image qdrant/qdrant:v1.20.2 Pulled   Volume documind_qdrant_storage Creating   Volume documind_qdrant_storage Created   Container documind-qdrant-1 Creating   Container documind-backend-1 Creating   Container documind-qdrant-1 Created   Container documind-backend-1 Created   Container documind-backend-1 Starting   Container documind-qdrant-1 Starting   Container documind-backend-1 Started  Error response from daemon: failed to set up container networking: driver failed programming external connectivity on endpoint documind-qdrant-1 (14b5f3ad6abf52bcbbfb6735969704c4a4dc738357578b29c5d6a4c51a63b65b): Bind for 127.0.0.1:6333 failed: port is already allocated |
| 6 compose down | PASS | stack stopped |


## Run 2026-12-01 14:22:45

- OS: Microsoft Windows NT 10.0.26300.0
- Docker: 29.2.1
- Compose: 5.0.2
- Profiles: default (backend, qdrant)
- Commands:
  - `docker version`
  - `docker compose  config --format json`
  - `docker compose run --rm backend alembic upgrade head`
  - `docker compose  up -d`
  - `docker compose  down`

| Step | Result | Detail |
|---|---|---|
| 1 docker version | PASS | server 29.2.1, compose 5.0.2 |
| 2 compose config | PASS | exit 0; loopback-only ports: backend:127.0.0.1:8000, qdrant:127.0.0.1:6333 |
| 3 compose up | FAIL | docker compose up -d exited 1:  Container documind-qdrant-1 Creating   Container documind-backend-1 Creating   Container documind-qdrant-1 Created   Container documind-backend-1 Created   Container documind-qdrant-1 Starting   Container documind-backend-1 Starting   Container documind-backend-1 Started  Error response from daemon: failed to set up container networking: driver failed programming external connectivity on endpoint documind-qdrant-1 (2535bc8ced1579453c29ca77ea0329c2a6ba4b36afc42148ae1f84744c7a6f3f): Bind for 127.0.0.1:6333 failed: port is already allocated |
| 6 compose down | PASS | stack stopped |


## Run 2026-12-01 14:23:17

- OS: Microsoft Windows NT 10.0.26300.0
- Docker: 29.2.1
- Compose: 5.0.2
- Profiles: default (backend, qdrant)
- Commands:
  - `docker version`
  - `docker compose  config --format json`
  - `docker compose run --rm backend alembic upgrade head`
  - `docker compose  up -d`
  - `docker compose  down`

| Step | Result | Detail |
|---|---|---|
| 1 docker version | PASS | server 29.2.1, compose 5.0.2 |
| 2 compose config | PASS | exit 0; loopback-only ports: backend:127.0.0.1:8000, qdrant:127.0.0.1:6333 |
| 3 compose up | FAIL | docker compose up -d exited 1:  Container documind-qdrant-1 Creating   Container documind-backend-1 Creating   Container documind-backend-1 Created   Container documind-qdrant-1 Created   Container documind-qdrant-1 Starting   Container documind-backend-1 Starting   Container documind-backend-1 Started  Error response from daemon: failed to set up container networking: driver failed programming external connectivity on endpoint documind-qdrant-1 (2be8dd2b0b3955db8e924accb35e147f39be3e7f0e10e889cde74b6ea07bc6ce): Bind for 127.0.0.1:6333 failed: port is already allocated |
| 6 compose down | PASS | stack stopped |


## Task 56.6 summary (2026-12-01)
- Environment: Windows NT 10.0.26300.0, Docker Desktop engine 29.2.1, Compose 5.0.2, host-native Ollama 11434 with qwen3:4b-instruct. Default profile only (no `ollama` profile).
- Commands:
  - `cd deployment; docker compose build backend` : PASS after one retry, 8 min 48 s, image `documind-backend:local` 3.76 GB. The first attempt failed with a transient Docker Hub timeout (`context deadline exceeded`) and succeeded on retry.
  - `powershell -NoProfile -File scripts\smoke.ps1` : four runs above. Overall result: FAIL (exit 1).
  - `cd backend; .\.venv\Scripts\python.exe -m pytest -m live tests/live/test_docker_smoke.py -q` : 1 failed (smoke.ps1 exit 1, the run at 14:23:17 is its section).
- Step results of the last run: 1 PASS, 2 PASS, 3 FAIL, 4 and 5 not reached, 6 PASS.
- Why step 3 failed, in order:
  1. 14:21:06: `alembic upgrade head` failed because `OLLAMA_MODEL` was missing. `backend/.env` did not exist. This is the documented prerequisite (deployment/README.md), not a defect. A gitignored `backend/.env` containing only `OLLAMA_MODEL=qwen3:4b-instruct` was created.
  2. 14:22:20: `up -d` failed while pulling `qdrant/qdrant:v1.20.2` (network). A manual `docker pull` then completed.
  3. 14:22:45 and 14:23:17: `up -d` failed with `Bind for 127.0.0.1:6333 failed: port is already allocated`. Another project's container, `infoconnect-search-engine-qdrant-1`, publishes 127.0.0.1:6333. It was not stopped because it does not belong to this project.
- Result: the full stack (qdrant plus backend, steps 3 to 5) is NOT verified on this machine. No Dockerfile, Compose or .dockerignore defect was found, and no file was changed to fix one.
- Partial check, not part of the script: `docker compose up -d backend` alone, then `GET http://127.0.0.1:8000/api/health` returned `status=degraded`, backend=available, database=available (migrated by alembic in step 3), ollama=available, vector_store=unavailable (Qdrant was not running). The backend container starts and reaches host Ollama through host.docker.internal. `docker compose down` followed.
- Models: the embedder and OCR model download (`docker compose run --rm backend python scripts/download_models.py --allow-online`) was not run, since the health check did not need it.
- To finish: stop the other project's Qdrant container (or free 6333), then rerun `powershell -NoProfile -File scripts\smoke.ps1` from `deployment` and the live wrapper.

## Manual verification (native path)
Steps, from the task text, for a machine where Docker is unavailable or the stack cannot be started:
1. Install Python deps in `backend\.venv`, copy `backend\.env.example` to `backend\.env` and set `OLLAMA_MODEL`.
2. From `backend`: `.\.venv\Scripts\python.exe -m alembic upgrade head`.
3. Start Qdrant (embedded local mode needs nothing) and run `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`.
4. `GET http://127.0.0.1:8000/api/health` returns the backend, database, ollama and vector_store statuses.
5. Loopback only: from the same machine, connecting to the LAN address of the host on port 8000 must be refused or time out.
6. From a second LAN device, `http://<host LAN IP>:8000` must not connect.

Results on 2026-12-01:
- Steps 1 to 3 and 5: NOT PERFORMED on the native path in this task.
- Step 4 (loopback health): covered by the Docker partial check above (backend container, health reached on 127.0.0.1:8000 with database, ollama available). This is not a native-path result.
- Step 6 (second LAN device): NOT PERFORMED. Not testable from this machine. This is not a pass.

## Run 2026-12-01 14:30:47

- OS: Microsoft Windows NT 10.0.26300.0
- Docker: 29.2.1
- Compose: 5.0.2
- Profiles: default (backend, qdrant)
- Qdrant host port: 6335
- Note: DOCUMIND_QDRANT_PORT=6335 was set because the default host port 6333 was not used for this run (it may be held by another local project).
- Commands:
  - `docker version`
  - `docker compose  config --format json`
  - `docker compose run --rm backend alembic upgrade head`
  - `docker compose  up -d`
  - `GET http://127.0.0.1:8000/api/health`
  - `Get-NetIPAddress; TcpClient.Connect(<non-loopback address>, <Qdrant port, default 6333> [and 11434]) with a 3 s timeout`
  - `docker compose  down`

| Step | Result | Detail |
|---|---|---|
| 1 docker version | PASS | server 29.2.1, compose 5.0.2 |
| 2 compose config | PASS | exit 0; loopback-only ports: backend:127.0.0.1:8000, qdrant:127.0.0.1:6335 |
| 3 compose up | PASS | migrated, then all services running within 120 s: backend, qdrant |
| 4 health | PASS | status healthy; backend=available, database=available, ollama=available, vector_store=available |
| 5 loopback-only | PASS | 192.168.127.1:6335 refused; 192.168.127.1:11434 refused; 127.0.0.1:6335 connected |
| 6 compose down | PASS | stack stopped |


## Run 2026-12-01 14:31:19

- OS: Microsoft Windows NT 10.0.26300.0
- Docker: 29.2.1
- Compose: 5.0.2
- Profiles: default (backend, qdrant)
- Qdrant host port: 6335
- Note: DOCUMIND_QDRANT_PORT=6335 was set because the default host port 6333 was not used for this run (it may be held by another local project).
- Commands:
  - `docker version`
  - `docker compose  config --format json`
  - `docker compose run --rm backend alembic upgrade head`
  - `docker compose  up -d`
  - `GET http://127.0.0.1:8000/api/health`
  - `Get-NetIPAddress; TcpClient.Connect(<non-loopback address>, <Qdrant port, default 6333> [and 11434]) with a 3 s timeout`
  - `docker compose  down`

| Step | Result | Detail |
|---|---|---|
| 1 docker version | PASS | server 29.2.1, compose 5.0.2 |
| 2 compose config | PASS | exit 0; loopback-only ports: backend:127.0.0.1:8000, qdrant:127.0.0.1:6335 |
| 3 compose up | PASS | migrated, then all services running within 120 s: backend, qdrant |
| 4 health | PASS | status healthy; backend=available, database=available, ollama=available, vector_store=available |
| 5 loopback-only | PASS | 192.168.127.1:6335 refused; 192.168.127.1:11434 refused; 127.0.0.1:6335 connected |
| 6 compose down | PASS | stack stopped |


## Task 56.6 final note (2026-12-01)
- The default host port 6333 was in use by another local project's Qdrant container (`infoconnect-search-engine-qdrant-1`, which publishes 127.0.0.1:6333-6334). That container was not touched. Port 6334 is held by it too, so the smoke run used `DOCUMIND_QDRANT_PORT=6335` (the user approved 6334; 6335 was the next free port). The Compose default stays 127.0.0.1:6333 (decision D-QDRANT-PORT-OVERRIDE).
- Run at 14:30:47 (`powershell -NoProfile -File scripts\smoke.ps1` from `deployment`): exit 0, steps 1 to 6 PASS. Health was `healthy` with backend, database, ollama and vector_store all available. Step 5 used the host address 192.168.127.1: ports 6335 and 11434 were refused there, and 127.0.0.1:6335 accepted.
- Live wrapper (`cd backend; .\.venv\Scripts\python.exe -m pytest -m live tests/live/test_docker_smoke.py -q`, same env var): 1 passed in 21.48 s. Its run is the section at 14:31:19, steps 1 to 6 PASS.
- Not verified: the embedder and OCR model download (`download_models.py --allow-online`) was not run and no smoke step needed it. A check from a second LAN device was not performed. The step 5 non-loopback address is 192.168.127.1, which may belong to a virtual adapter rather than the physical LAN.
- Summary status: the earlier FAIL at step 3 is superseded. The Docker stack (backend plus Qdrant) is verified on this machine with the port override. No Dockerfile, Compose or .dockerignore defect was found.

## Run 2026-12-01 16:11:59

- OS: Microsoft Windows NT 10.0.26300.0
- Docker: 29.2.1
- Compose: 5.0.2
- Profiles: default (backend, qdrant)
- Qdrant host port: 6335
- Note: DOCUMIND_QDRANT_PORT=6335 was set because the default host port 6333 was not used for this run (it may be held by another local project).
- Commands:
  - `docker version`
  - `docker compose  config --format json`
  - `docker compose run --rm backend alembic upgrade head`
  - `docker compose  up -d`
  - `GET http://127.0.0.1:8000/api/health`
  - `Get-NetIPAddress; TcpClient.Connect(<non-loopback address>, <Qdrant port, default 6333> [and 11434]) with a 3 s timeout`
  - `docker compose  down`

| Step | Result | Detail |
|---|---|---|
| 1 docker version | PASS | server 29.2.1, compose 5.0.2 |
| 2 compose config | PASS | exit 0; loopback-only ports: backend:127.0.0.1:8000, qdrant:127.0.0.1:6335 |
| 3 compose up | PASS | migrated, then all services running within 120 s: backend, qdrant |
| 4 health | PASS | status healthy; backend=available, database=available, ollama=available, vector_store=available |
| 5 loopback-only | PASS | 192.168.127.1:6335 refused; 192.168.127.1:11434 refused; 127.0.0.1:6335 connected |
| 6 compose down | PASS | stack stopped |

