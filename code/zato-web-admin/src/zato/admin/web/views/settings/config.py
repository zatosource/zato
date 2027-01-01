# -*- coding: utf-8 -*-

"""
Copyright (C) 2025, Zato Source s.r.o. https://zato.io

Licensed under AGPLv3, see LICENSE.txt for terms and conditions.
"""

python_packages_page_config = {}
python_packages_page_config['title'] = 'Install Python packages'
python_packages_page_config['api_prefix'] = '/zato/python-packages/'
python_packages_page_config['step1_label'] = 'Installing packages'
python_packages_page_config['step2_label'] = 'Restart'
python_packages_page_config['check_button_label'] = 'Test'
python_packages_page_config['action_button_label'] = 'Save'
python_packages_page_config['version_section_title'] = 'Install Python packages'
python_packages_page_config['config_section_title'] = 'Config'
python_packages_page_config['logs_section_title'] = 'Installation log'
python_packages_page_config['save_button_label'] = 'Save'
python_packages_page_config['download_logs_label'] = 'Download full logs'
python_packages_page_config['show_sidebar'] = False
python_packages_page_config['show_restart_steps'] = True
python_packages_page_config['show_allow_delete'] = True
python_packages_page_config['panel_width'] = '55%'
python_packages_page_config['restart_step_id'] = 'install'
python_packages_page_config['restart_step_label'] = python_packages_page_config['step2_label']
python_packages_page_config['textarea_id'] = 'requirements'
python_packages_page_config['textarea_label'] = 'Requirements'
python_packages_page_config['textarea_placeholder'] = 'One package per line, e.g.:\natlassian-python-api\nazure-storage-blob'
python_packages_page_config['content_rows'] = []

env_variables_page_config = {}
env_variables_page_config['title'] = 'Environment variables'
env_variables_page_config['api_prefix'] = '/zato/env-variables/'
env_variables_page_config['step1_label'] = 'Saving'
env_variables_page_config['step2_label'] = ''
env_variables_page_config['check_button_label'] = 'Test'
env_variables_page_config['action_button_label'] = 'Save'
env_variables_page_config['version_section_title'] = 'Environment variables'
env_variables_page_config['config_section_title'] = ''
env_variables_page_config['logs_section_title'] = ''
env_variables_page_config['save_button_label'] = 'Save'
env_variables_page_config['download_logs_label'] = ''
env_variables_page_config['show_sidebar'] = False
env_variables_page_config['show_restart_steps'] = False
env_variables_page_config['show_allow_delete'] = True
env_variables_page_config['panel_width'] = '55%'
env_variables_page_config['restart_step_id'] = ''
env_variables_page_config['restart_step_label'] = ''
env_variables_page_config['textarea_id'] = 'env-variables'
env_variables_page_config['textarea_label'] = 'Variables'
env_variables_page_config['textarea_placeholder'] = 'KEY=value, one per line, e.g.:\nMY_API_KEY=abc123\nDEBUG=1'
env_variables_page_config['content_rows'] = []

sbom_page_config = {}
sbom_page_config['title'] = 'CycloneDX SBOM'
sbom_page_config['api_prefix'] = '/zato/sbom/'
sbom_page_config['version_section_title'] = 'CycloneDX SBOM'
sbom_page_config['show_sidebar'] = False
sbom_page_config['show_restart_steps'] = False
sbom_page_config['panel_width'] = '55%'
sbom_page_config['textarea_id'] = 'sbom'
sbom_page_config['copy_button_label'] = 'Copy'
sbom_page_config['no_sbom_message'] = 'No SBOM found, generate one with: make sbom'
sbom_page_config['content_rows'] = []
