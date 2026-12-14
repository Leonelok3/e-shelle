from unittest.mock import patch

from django.test import TestCase
from django.urls import get_script_prefix, reverse


class ProjectApiTests(TestCase):
    @patch('threading.Thread.start')
    def test_create_project_endpoint(self, start_generation):
        mount = get_script_prefix().rstrip('/')
        path = reverse('api:project-list-create').removeprefix(mount)
        response = self.client.post(
            path,
            {'prompt': 'Une histoire courte pour tester l’API'},
            content_type='application/json',
            SCRIPT_NAME=mount,
        )
        self.assertEqual(response.status_code, 201)
        self.assertIn('id', response.json())
        self.assertEqual(response.json()['prompt'], 'Une histoire courte pour tester l’API')
        start_generation.assert_called_once()
