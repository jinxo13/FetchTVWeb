import json
import logging
import unittest
from unittest.mock import Mock

import requests

from services import enhancer_artwork
from services.enhancer_artwork import EnhancerArtwork, Picture

ENHANCER = 'http://192.0.2.20:5006'


def setUpModule():
    logging.disable(logging.CRITICAL)  # an enhancer that does not answer is logged


def tearDownModule():
    logging.disable(logging.NOTSET)


class FakeAnswer:
    def __init__(self, status=200, body=b'jpeg bytes', content_type='image/jpeg'):
        self.status_code = status
        self.body = body
        self.headers = {'Content-Type': content_type} if content_type else {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_content(self, size):
        for start in range(0, len(self.body), size):
            yield self.body[start:start + size]


class FakeEnhancer:
    """Stands in for requests.get: records each request and gives the next answer (or raises it)"""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, url, params=None, timeout=None, stream=False):
        self.requests.append((url, params, stream))
        answer = self.answers.pop(0) if self.answers else FakeAnswer()
        if isinstance(answer, Exception):
            raise answer
        return answer


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class SettingTests(unittest.TestCase):
    def test_unset_means_no_pictures(self):
        self.assertIsNone(EnhancerArtwork.from_setting(None))
        self.assertIsNone(EnhancerArtwork.from_setting('  '))

    def test_an_address_that_is_not_http_is_refused(self):
        for value in ('192.0.2.20:5006', 'ftp://192.0.2.20/', 'http://'):
            self.assertIsNone(EnhancerArtwork.from_setting(value), value)

    def test_the_trailing_slash_is_dropped(self):
        self.assertEqual(EnhancerArtwork.from_setting(f' {ENHANCER}/ ').base_url, ENHANCER)


class HasArtworkTests(unittest.TestCase):
    def test_whether_it_has_a_key(self):
        enhancer = FakeEnhancer(FakeAnswer(body=b'{"artwork_titles": 0}'), FakeAnswer(body=b'{"guide": false}'),
                                FakeAnswer(body=b'{"built": 1}'), FakeAnswer(503, b'{"healthy": false}'),  # a guide not built yet
                                FakeAnswer(body=b'[]'), FakeAnswer(body=b'text'), requests.ConnectionError())
        artwork = EnhancerArtwork(ENHANCER, get=enhancer)
        self.assertEqual([artwork.has_artwork() for _ in range(7)], [True, False, False, None, None, None, None])


class GuideTests(unittest.TestCase):
    def test_which_guide_is_used(self):
        get = FakeEnhancer(FakeAnswer(body=b'{"guide": ""}'), FakeAnswer(404), FakeAnswer(body=b'[]'),
                           FakeAnswer(body=b'x'), requests.ConnectionError())
        enhancer = EnhancerArtwork(ENHANCER, get=get)
        self.assertEqual([enhancer.guide() for _ in range(5)], [{'guide': ''}, None, None, None, None])
        self.assertEqual(get.requests[0][0], ENHANCER + '/guide.json')

    def test_the_setup_token_goes_with_the_guide_request(self):
        get = Mock(side_effect=requests.ConnectionError)
        EnhancerArtwork.from_setting(ENHANCER, ' made-up ').guide()
        enhancer = EnhancerArtwork(ENHANCER, get=get, token='made-up')
        enhancer.guide()
        self.assertEqual(get.call_args.kwargs['headers'], {'Authorization': 'Bearer made-up'})

    def test_giving_a_key(self):
        def answer(status, found=None):
            return Mock(status_code=status, json=Mock(return_value=found))

        for given, words in ((answer(200), ''), (answer(404), 'cannot take a key'), (answer(401), 'another SETUP_TOKEN'),
                             (answer(422, {'error': 'TMDB does not accept that key'}), 'does not accept'),
                             (answer(500, []), 'did not answer'), (requests.ConnectionError(), 'did not answer')):
            post = Mock(side_effect=[given])
            enhancer = EnhancerArtwork(ENHANCER, post=post, token='made-up')
            said = enhancer.set_key('a-made-up-key-0123')
            self.assertIn(words, said)
            self.assertEqual(bool(said), bool(words))
        self.assertEqual(post.call_args.args[0], ENHANCER + '/setup/tmdb.json')
        self.assertFalse(post.call_args.kwargs['allow_redirects'])

    def test_a_newer_enhancer_says_whether_it_has_artwork(self):
        get = FakeEnhancer(FakeAnswer(body=b'{"artwork": true, "built": 1}'), FakeAnswer(body=b'{"artwork": false}'))
        enhancer = EnhancerArtwork(ENHANCER, get=get)
        self.assertEqual([enhancer.has_artwork(), enhancer.has_artwork()], [True, False])

    def test_choosing_a_guide(self):
        def answer(status, found):
            return Mock(status_code=status, json=Mock(**({'side_effect': found} if isinstance(found, Exception)
                                                         else {'return_value': found})))

        off = {'error': 'EPG-Art-Enhancer did not answer'}
        for given, expected in ((answer(200, {'guide': 'Area'}), {'guide': 'Area'}),
                                (answer(400, {'error': 'Not a guide'}), {'error': 'Not a guide'}),
                                (answer(404, ValueError()), off), (answer(500, {}), off), (answer(200, []), off),
                                (requests.ConnectionError(), off)):
            post = Mock(side_effect=[given])
            self.assertEqual(EnhancerArtwork(ENHANCER, post=post).choose_guide({'action': 'enter'}), expected)
            self.assertEqual(post.call_args.kwargs['json'], {'action': 'enter'})


class PictureTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def artwork(self, *answers):
        self.enhancer = FakeEnhancer(*answers)
        return EnhancerArtwork(ENHANCER + '/', get=self.enhancer, clock=self.clock)

    def test_a_poster_is_passed_on(self):
        picture = self.artwork(FakeAnswer(content_type='image/jpeg; charset=binary')).picture('poster', ' Danger Man ')
        self.assertEqual(picture, Picture(b'jpeg bytes', 'image/jpeg'))
        self.assertEqual(self.enhancer.requests, [(ENHANCER + '/artwork/poster', {'title': 'Danger Man'}, True)])

    def test_a_landscape_picture(self):
        artwork = self.artwork(FakeAnswer(body=b'png', content_type='image/png'))
        self.assertEqual(artwork.picture('landscape', 'Show'), Picture(b'png', 'image/png'))
        self.assertEqual(self.enhancer.requests[0][0], ENHANCER + '/artwork/landscape')

    def test_nothing_is_asked_for_a_bad_kind_or_no_title(self):
        artwork = self.artwork()
        self.assertIsNone(artwork.picture('banner', 'Show'))
        self.assertIsNone(artwork.picture('poster', '  '))
        self.assertIsNone(artwork.picture('poster', None))
        self.assertEqual(self.enhancer.requests, [])

    def test_no_picture_is_not_a_failure(self):
        artwork = self.artwork(FakeAnswer(status=404), FakeAnswer())
        self.assertIsNone(artwork.picture('poster', 'News'))
        self.assertIsNotNone(artwork.picture('poster', 'Show'))  # asked straight away

    def test_an_empty_picture_is_none(self):
        self.assertIsNone(self.artwork(FakeAnswer(body=b'')).picture('poster', 'Show'))

    def test_an_enhancer_that_does_not_answer_is_left_alone_for_a_while(self):
        artwork = self.artwork(requests.ConnectTimeout('no answer'), FakeAnswer())
        self.assertIsNone(artwork.picture('poster', 'Show'))
        self.clock.now += enhancer_artwork.RETRY_SEC - 1
        self.assertIsNone(artwork.picture('poster', 'Show'))
        self.assertEqual(len(self.enhancer.requests), 1)
        self.clock.now += 1
        self.assertIsNotNone(artwork.picture('poster', 'Show'))
        self.assertEqual(len(self.enhancer.requests), 2)

    def test_errors_and_wrong_answers_count_as_failures(self):
        for answer in (FakeAnswer(status=500), FakeAnswer(content_type='text/html'), FakeAnswer(content_type=''),
                       requests.ConnectionError('refused'), OSError('reset')):
            with self.subTest(answer=answer):
                artwork = self.artwork(answer, FakeAnswer())
                self.assertIsNone(artwork.picture('poster', 'Show'))
                self.assertIsNone(artwork.picture('poster', 'Show'))
                self.assertEqual(len(self.enhancer.requests), 1)

    def test_a_picture_that_is_too_big_is_dropped(self):
        body = b'x' * (enhancer_artwork.MAX_BYTES + 1)
        self.assertIsNone(self.artwork(FakeAnswer(body=body)).picture('poster', 'Show'))


class DetailsTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def artwork(self, *answers):
        self.enhancer = FakeEnhancer(*answers)
        return EnhancerArtwork(ENHANCER, get=self.enhancer, clock=self.clock)

    def test_details_are_passed_on(self):
        body = json.dumps({'name': 'Bluey', 'genres': ['Animation']}).encode()
        details = self.artwork(FakeAnswer(body=body, content_type='application/json')).details(' Bluey ')
        self.assertEqual(details, {'name': 'Bluey', 'genres': ['Animation']})
        self.assertEqual(self.enhancer.requests, [(ENHANCER + '/artwork/details', {'title': 'Bluey'}, True)])

    def test_an_episode_is_passed_on(self):
        artwork = self.artwork(FakeAnswer(body=b'{}', content_type='application/json'))
        artwork.details('Bluey', {'season': '2', 'episode': '5'})
        self.assertEqual(self.enhancer.requests[0][1], {'title': 'Bluey', 'season': '2', 'episode': '5'})

    def test_nothing_known_or_no_title(self):
        artwork = self.artwork(FakeAnswer(status=404), FakeAnswer(body=b'{}'))
        self.assertIsNone(artwork.details('Nothing'))
        self.assertIsNone(artwork.details('  '))
        self.assertEqual(len(self.enhancer.requests), 1)
        self.assertEqual(artwork.details('Next'), {}, 'a 404 is not a failure')

    def test_bad_answers_give_nothing(self):
        for body in (b'not json', b'[1, 2]', b'', b'x' * (enhancer_artwork.MAX_DETAILS_BYTES + 1)):
            with self.subTest(body=body[:10]):
                self.assertIsNone(self.artwork(FakeAnswer(body=body)).details('Show'))

    def test_an_enhancer_that_does_not_answer_is_left_alone_for_a_while(self):
        artwork = self.artwork(requests.ConnectTimeout('no answer'), FakeAnswer(status=500))
        self.assertIsNone(artwork.details('Show'))
        self.assertIsNone(artwork.picture('poster', 'Show'), 'pictures rest too')
        self.assertEqual(len(self.enhancer.requests), 1)
        self.clock.now += enhancer_artwork.RETRY_SEC
        self.assertIsNone(artwork.details('Show'))
        self.assertIsNone(artwork.details('Show'), 'a server error rests it again')
        self.assertEqual(len(self.enhancer.requests), 2)


class MatchTests(unittest.TestCase):
    def test_searching(self):
        enhancer = FakeEnhancer(FakeAnswer(body=b'{"results": [{"tmdb": "tv/9"}]}'), FakeAnswer(status=502),
                      FakeAnswer(body=b'[]'), OSError('off'))
        artwork = enhancer_artwork.EnhancerArtwork('http://enhancer.example.lan', get=enhancer)
        self.assertEqual(artwork.matches('Show', 'words'), [{'tmdb': 'tv/9'}])
        self.assertEqual(enhancer.requests[0][:2],
                         ('http://enhancer.example.lan/artwork/search.json', {'title': 'Show', 'q': 'words'}))
        for _ in range(3):
            self.assertIsNone(artwork.matches('Show', 'words'))

    def test_an_actor(self):
        imdb = 'https://www.imdb.com/name/nm0000007/'
        enhancer = FakeEnhancer(FakeAnswer(body=b'{"link": "%s"}' % imdb.encode()), FakeAnswer(status=404),
                      FakeAnswer(body=b'{"link": "https://evil.example/"}'), OSError('off'))
        artwork = enhancer_artwork.EnhancerArtwork('http://enhancer.example.lan', get=enhancer)
        self.assertEqual(artwork.person(7), imdb)
        for _ in range(3):
            self.assertEqual(artwork.person(7), 'https://www.themoviedb.org/person/7')

    def test_keeping_a_choice(self):
        answers = [Mock(status_code=303), Mock(status_code=400), OSError('off')]
        post = Mock(side_effect=answers)
        artwork = enhancer_artwork.EnhancerArtwork('http://enhancer.example.lan', post=post)
        self.assertEqual([artwork.choose('Show', 'set', 'tv/9') for _ in answers], [True, False, False])
        self.assertEqual(post.call_args.args, ('http://enhancer.example.lan/artwork',))
        self.assertEqual(post.call_args.kwargs['data'], {'title': 'Show', 'action': 'set', 'reference': 'tv/9'})


if __name__ == '__main__':
    unittest.main()
