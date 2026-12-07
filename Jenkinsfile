pipeline {
    agent { label 'ideaxis-windows' }

    options {
        disableConcurrentBuilds()
        skipDefaultCheckout()
        buildDiscarder(logRotator(numToKeepStr: '15', artifactNumToKeepStr: '10'))
        timeout(time: 180, unit: 'MINUTES')
    }

    triggers {
        pollSCM('H/15 * * * *')
        cron('TZ=Asia/Karachi\nH 2 * * *')
    }

    parameters {
        choice(name: 'MODE', choices: ['verify', 'images', 'nightly', 'development', 'release'],
            description: 'Verify code, scan locally, evaluate fixtures, or deliver current merged main.')
        choice(name: 'DELIVERY_PROFILE', choices: ['base', 'knowledge', 'scoring', 'full'],
            description: 'Choose the exact Kubernetes overlay and image inventory.')
        booleanParam(name: 'SCHEMA_COMPATIBLE', defaultValue: false,
            description: 'Confirm the reviewed migration permits app-only rollback.')
    }

    stages {
        stage('Checkout and verify source') {
            steps {
                deleteDir()
                checkout scm
                script {
                    env.RUN_MODE = currentBuild.getBuildCauses('hudson.triggers.TimerTrigger$TimerTriggerCause') ?
                        'nightly' : params.MODE
                    if (currentBuild.getBuildCauses('hudson.triggers.SCMTrigger$SCMTriggerCause') &&
                            env.IDEAXIS_AUTO_DEVELOPMENT == 'true') {
                        env.RUN_MODE = 'development'
                    }
                    env.IDEAXIS_DELIVERY_PROFILE = params.DELIVERY_PROFILE
                    currentBuild.description = env.RUN_MODE + ' / ' + env.IDEAXIS_DELIVERY_PROFILE
                }
                bat '@py -3.12 -m scripts.delivery verify'
                script {
                    if (env.RUN_MODE in ['development', 'release']) {
                        bat '@py -3.12 -m scripts.delivery trust'
                        if (env.IDEAXIS_ENABLE_REGISTRY_WRITE != 'true') {
                            error('The operator has not enabled registry publication.')
                        }
                        if (!params.SCHEMA_COMPATIBLE && env.IDEAXIS_SCHEMA_ROLLBACK_SAFE != 'true') {
                            error('Confirm the reviewed migration permits application rollback.')
                        }
                    }
                }
            }
        }

        stage('Python environment') {
            steps {
                withEnv(['IDEAXIS_TEST_DATABASE_URL=', 'IDEAXIS_TEST_REDIS_URL=',
                         'IDEAXIS_REQUIRE_INTEGRATION=']) {
                    bat '''
                    @echo off
                    py -3.12 -m venv .venv || exit /b 1
                    .venv\\Scripts\\python -m pip install --only-binary=:all: --require-hashes -r requirements-dev.txt
                    '''
                }
            }
        }

        stage('Quality and tests') {
            when { expression { env.RUN_MODE != 'nightly' } }
            steps {
                withEnv(['IDEAXIS_TEST_DATABASE_URL=', 'IDEAXIS_TEST_REDIS_URL=',
                         'IDEAXIS_REQUIRE_INTEGRATION=']) {
                    bat '''
                    @echo off
                    .venv\\Scripts\\python -m ruff check . || exit /b 1
                    .venv\\Scripts\\python -m ruff format --check . || exit /b 1
                    .venv\\Scripts\\python -m mypy || exit /b 1
                    .venv\\Scripts\\python -c "from pathlib import Path; Path('delivery-results').mkdir(exist_ok=True)" || exit /b 1
                    .venv\\Scripts\\python -m pytest -q --junitxml delivery-results\\tests.xml
                    '''
                }
            }
        }

        stage('Validate delivery overlays') {
            when { expression { env.RUN_MODE != 'nightly' } }
            steps {
                bat '@.venv\\Scripts\\python -m scripts.deploy_release --validate-overlays'
            }
        }

        stage('Evaluation gate') {
            when { expression { env.RUN_MODE in ['nightly', 'development', 'release'] } }
            steps {
                bat '@.venv\\Scripts\\python -m scripts.delivery_evaluation %RUN_MODE% --candidate delivery-results\\candidate-evaluation.json'
            }
        }

        stage('Build and scan in sequence') {
            when { expression { env.RUN_MODE in ['images', 'development', 'release'] } }
            steps {
                bat '@.venv\\Scripts\\python -m scripts.delivery build'
            }
        }

        stage('Publish and verify registry digests') {
            when { expression { env.RUN_MODE in ['development', 'release'] } }
            steps {
                withCredentials([usernamePassword(credentialsId: 'ideaxis-ghcr-push',
                        usernameVariable: 'IDEAXIS_REGISTRY_USER', passwordVariable: 'IDEAXIS_REGISTRY_TOKEN')]) {
                    bat '@.venv\\Scripts\\python -m scripts.delivery publish'
                }
            }
        }

        stage('Deploy, verify rollout and smoke') {
            when { expression { env.RUN_MODE in ['development', 'release'] } }
            steps {
                script {
                    def schemaCompatible = params.SCHEMA_COMPATIBLE ||
                        env.IDEAXIS_SCHEMA_ROLLBACK_SAFE == 'true'
                    withEnv(["IDEAXIS_SCHEMA_ROLLBACK_SAFE=${schemaCompatible}"]) {
                        withCredentials([file(credentialsId: 'ideaxis-kubeconfig', variable: 'KUBECONFIG')]) {
                            bat '@.venv\\Scripts\\python -m scripts.deploy_release'
                        }
                    }
                }
            }
        }
    }

    post {
        always {
            archiveArtifacts artifacts: 'delivery-results/*.json,delivery-results/*.xml',
                allowEmptyArchive: true
        }
    }
}
