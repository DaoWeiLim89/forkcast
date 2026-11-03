from datetime import date
from django.test import TestCase, Client, override_settings
from dining.models import Dish, DiningHall, Menu, MenuItem
from users.models import User, Survey
from .models import Review, DishSuggestion, DishComparedToAverage, SuggestionVote


class ConnectedAppTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email='one@example.com', username='one', password='test-password')
        self.other = User.objects.create_user(email='two@example.com', username='two', password='test-password')
        self.dish = Dish.objects.create(food_version_id='v1', food_id='f1', name='Vegetable Curry', calories=200, diet_and_allergen_labels=['Vegetarian'])
        self.hall = DiningHall.objects.create(hall_id='58415', name='North Dining Hall')
        self.menu = Menu.objects.create(date=date(2026,10,28), dining_hall=self.hall, meal_id='28863', meal='Dinner')
        MenuItem.objects.create(menu=self.menu, dish=self.dish, menu_item_id='source-item', station_id='source-station', station='Global Compass')
        self.client.force_login(self.user)

    def test_menu_preserves_source_relationships(self):
        response = self.client.get('/api/menus/?date=2026-10-28&hall=58415&meal=Dinner')
        self.assertEqual(response.status_code, 200)
        data = response.json()['menus'][0]
        self.assertEqual(data['hall'], self.hall.name)
        self.assertEqual(data['stations'][0]['name'], 'Global Compass')
        self.assertEqual(data['stations'][0]['dishes'][0]['id'], self.dish.pk)
        self.assertEqual(self.client.get('/api/menus/?date=bad').status_code, 400)
        self.assertEqual(self.client.get('/api/menus/?date=2026-11-02').json()['menus'], [])

    def test_search_and_dish_details(self):
        self.assertEqual(self.client.get('/api/dishes/?q=curry').json()['count'], 1)
        self.assertEqual(self.client.get('/api/dishes/?q=unknown').json()['count'], 0)
        detail = self.client.get(f'/api/dishes/{self.dish.pk}/').json()
        self.assertEqual(detail['calories'], 200)
        self.assertEqual(detail['labels'], ['Vegetarian'])
        self.assertEqual(self.client.get('/api/dishes/?offset=bad').status_code, 400)

    def test_review_create_update_aggregate_and_delete(self):
        values = {'dish':self.dish.pk, 'score':4, 'comment':'Good curry'}
        response = self.client.post('/api/reviews/', values, content_type='application/json')
        self.assertEqual(response.status_code, 201)
        pk = response.json()['id']
        values.update(score=5, comment='Great curry')
        self.assertEqual(self.client.post('/api/reviews/', values, content_type='application/json').status_code, 200)
        self.assertEqual(Review.objects.count(), 1)
        detail = self.client.get(f'/api/dishes/{self.dish.pk}/').json()
        self.assertEqual(detail['average_rating'], 5)
        self.assertEqual(detail['my_review']['comment'], 'Great curry')
        self.assertEqual(self.client.delete(f'/api/reviews/{pk}/').status_code, 204)
        self.assertEqual(Review.objects.count(), 0)

    def test_review_is_per_dish_and_trend_vote_is_daily(self):
        url = '/api/reviews/'
        self.assertEqual(self.client.post(url, {'dish': self.dish.pk, 'score': 4}, content_type='application/json').status_code, 201)
        self.assertEqual(self.client.post(url, {'dish': self.dish.pk, 'score': 4.5}, content_type='application/json').status_code, 200)
        self.assertEqual(Review.objects.count(), 1)

        vote_url = f'/api/dishes/{self.dish.pk}/trend-vote/'
        self.assertEqual(self.client.post(vote_url, {'value': 1}, content_type='application/json').status_code, 200)
        trend = self.client.get(f'/api/dishes/{self.dish.pk}/').json()['trend']
        self.assertEqual((trend['better'], trend['average'], trend['worse'], trend['my_vote']), (1, 0, 0, 1))
        self.assertEqual(self.client.post(vote_url, {'value': 0}, content_type='application/json').status_code, 200)
        self.assertEqual(DishComparedToAverage.objects.count(), 1)
        trend = self.client.get(f'/api/dishes/{self.dish.pk}/').json()['trend']
        self.assertEqual((trend['better'], trend['average'], trend['worse'], trend['my_vote']), (0, 1, 0, 0))
        self.assertEqual(self.client.post(vote_url, {'value': -1}, content_type='application/json').status_code, 200)
        trend = self.client.get(f'/api/dishes/{self.dish.pk}/').json()['trend']
        self.assertEqual((trend['better'], trend['average'], trend['worse'], trend['my_vote']), (0, 0, 1, -1))
        self.assertEqual(self.client.delete(vote_url).status_code, 200)
        self.assertEqual(DishComparedToAverage.objects.count(), 0)
        self.assertEqual(self.client.get(f'/api/dishes/{self.dish.pk}/').json()['trend']['my_vote'], None)

        self.client.logout()
        self.assertEqual(self.client.post(vote_url, {'value': 1}, content_type='application/json').status_code, 403)

    def test_other_users_cannot_delete_review(self):
        review = Review.objects.create(student=self.other, dish=self.dish, score=3)
        self.assertEqual(self.client.delete(f'/api/reviews/{review.pk}/').status_code, 404)
        self.assertTrue(Review.objects.filter(pk=review.pk).exists())

    def test_review_validation_and_guest_access(self):
        for values in ({'dish':self.dish.pk}, {'dish':self.dish.pk,'score':6}, {'dish':self.dish.pk,'score':4.2}, {'dish':self.dish.pk,'score':4,'media_url':'javascript:alert(1)'}):
            self.assertEqual(self.client.post('/api/reviews/', values, content_type='application/json').status_code, 400)
        self.client.logout()
        self.assertEqual(self.client.get('/api/reviews/').status_code, 200)
        self.assertEqual(self.client.post('/api/reviews/', {'dish':self.dish.pk,'score':4}, content_type='application/json').status_code, 403)
        self.assertEqual(self.client.post('/api/suggestions/', {'content':'Soup'}, content_type='application/json').status_code, 403)

    def test_suggestion_edit_vote_switch_remove_and_delete(self):
        response = self.client.post('/api/suggestions/', {'content':'More curry'}, content_type='application/json')
        self.assertEqual(response.status_code, 201)
        pk = response.json()['id']
        self.assertEqual(self.client.put(f'/api/suggestions/{pk}/', {'content':'More vegetable curry'}, content_type='application/json').status_code, 200)
        for value, score in [(1,1),(1,1),(-1,-1),(0,0)]:
            response = self.client.put(f'/api/suggestions/{pk}/vote/', {'value':value}, content_type='application/json')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['score'], score)
        self.assertEqual(SuggestionVote.objects.count(), 0)
        self.assertEqual(self.client.delete(f'/api/suggestions/{pk}/').status_code, 204)
        self.assertFalse(DishSuggestion.objects.exists())

    def test_other_users_cannot_edit_or_delete_suggestion(self):
        item = DishSuggestion.objects.create(student=self.other, content='Original')
        self.assertEqual(self.client.put(f'/api/suggestions/{item.pk}/', {'content':'Changed'}, content_type='application/json').status_code, 404)
        self.assertEqual(self.client.delete(f'/api/suggestions/{item.pk}/').status_code, 404)
        item.refresh_from_db()
        self.assertEqual(item.content,'Original')

    def test_recommendations_use_survey_and_rating_history(self):
        Survey.objects.create(student=self.user, dietary_restrictions=['vegetarian'], favorite_cuisines=['Indian'])
        response = self.client.get('/api/recommendations/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['results'][0]['id'],self.dish.pk)
        self.assertIn('Indian', response.json()['results'][0]['reason'])
        Review.objects.create(student=self.user,dish=self.dish,score=1)
        self.assertEqual(self.client.get('/api/recommendations/').json()['results'],[])
        self.client.logout()
        self.assertEqual(self.client.get('/api/recommendations/').status_code,403)

    def test_recommendations_exclude_saved_allergies_and_dislikes(self):
        survey = Survey.objects.create(student=self.user, allergies=["Dairy"])
        self.dish.diet_and_allergen_labels = ["Vegetarian", "Dairy"]
        self.dish.save()
        self.assertEqual(self.client.get('/api/recommendations/').json()['results'], [])
        survey.allergies = []
        survey.disliked_ingredients = ["curry"]
        survey.save()
        self.assertEqual(self.client.get('/api/recommendations/').json()['results'], [])
        survey.disliked_ingredients = []
        survey.save()
        self.assertEqual(len(self.client.get('/api/recommendations/').json()['results']), 1)

    @override_settings(ALLOWED_HOSTS=['127.0.0.1'], CSRF_TRUSTED_ORIGINS=['http://127.0.0.1:5175'])
    def test_feedback_requires_csrf_even_when_signed_in(self):
        client = Client(enforce_csrf_checks=True, HTTP_HOST='127.0.0.1:8000')
        client.force_login(self.user)
        values = {'dish':self.dish.pk,'score':4}
        self.assertEqual(client.post('/api/reviews/',values,content_type='application/json').status_code,403)
        token=client.get('/api/auth/csrf/').json()['csrfToken']
        response=client.post('/api/reviews/',values,content_type='application/json',HTTP_ORIGIN='http://127.0.0.1:5175',HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code,201)
