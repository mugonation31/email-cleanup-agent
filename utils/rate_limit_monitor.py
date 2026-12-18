"""
Rate Limit Monitor - Hybrid Approach
Tracks OpenAI API usage using both response headers and local counter
Provides proactive warnings at 1000, 500, 100, 50 requests remaining
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path


class RateLimitMonitor:
    """Monitor OpenAI rate limits with hybrid tracking (headers + local counter)"""

    # Warning thresholds
    THRESHOLDS = {
        1000: 'INFO',      # Informational - still plenty left
        500: 'CAUTION',    # Yellow zone - monitor usage
        100: 'WARNING',    # Red zone - be careful
        50: 'CRITICAL'     # Critical - stop soon!
    }

    def __init__(self, cache_file='rate_limit_cache.json'):
        """
        Initialize rate limit monitor

        Args:
            cache_file: Path to store rate limit data
        """
        self.cache_file = cache_file
        self.data = self._load_cache()

    def _load_cache(self):
        """Load cached rate limit data"""
        if os.path.exists(self.cache_file):
            try:
                with open(self.cache_file, 'r') as f:
                    data = json.load(f)

                # Check if it's a new day (reset at midnight UTC)
                if self._is_new_day(data.get('last_reset')):
                    return self._create_new_day_data()

                return data
            except:
                return self._create_new_day_data()
        else:
            return self._create_new_day_data()

    def _save_cache(self):
        """Save rate limit data to cache"""
        try:
            with open(self.cache_file, 'w') as f:
                json.dump(self.data, f, indent=2)
        except Exception as e:
            print(f"⚠️ Could not save rate limit cache: {e}")

    def _create_new_day_data(self):
        """Create fresh data structure for new day"""
        now = datetime.now(timezone.utc)
        return {
            'daily_limit': 10000,
            'requests_made': 0,
            'requests_remaining': 10000,
            'last_reset': now.isoformat(),
            'last_updated': now.isoformat(),
            'warnings_shown': []  # Track which warnings we've already shown
        }

    def _is_new_day(self, last_reset_str):
        """Check if we've crossed midnight UTC since last reset"""
        if not last_reset_str:
            return True

        try:
            last_reset = datetime.fromisoformat(last_reset_str)
            now = datetime.now(timezone.utc)

            # Different day?
            return last_reset.date() != now.date()
        except:
            return True

    def update_from_headers(self, response_headers):
        """
        Update rate limit data from OpenAI response headers

        Args:
            response_headers: Dict of response headers from OpenAI API

        Returns:
            dict: Current rate limit status
        """
        # OpenAI headers (example):
        # x-ratelimit-limit-requests: 10000
        # x-ratelimit-remaining-requests: 9500
        # x-ratelimit-reset-requests: 8h32m15s

        try:
            if 'x-ratelimit-limit-requests' in response_headers:
                self.data['daily_limit'] = int(response_headers['x-ratelimit-limit-requests'])

            if 'x-ratelimit-remaining-requests' in response_headers:
                self.data['requests_remaining'] = int(response_headers['x-ratelimit-remaining-requests'])
                self.data['requests_made'] = self.data['daily_limit'] - self.data['requests_remaining']

            self.data['last_updated'] = datetime.now(timezone.utc).isoformat()
            self._save_cache()

        except Exception as e:
            print(f"⚠️ Could not parse rate limit headers: {e}")

        return self.get_status()

    def increment_counter(self):
        """
        Increment local request counter (fallback when headers not available)
        """
        self.data['requests_made'] += 1
        self.data['requests_remaining'] = self.data['daily_limit'] - self.data['requests_made']
        self.data['last_updated'] = datetime.now(timezone.utc).isoformat()
        self._save_cache()

    def get_status(self):
        """
        Get current rate limit status

        Returns:
            dict: {
                'requests_remaining': int,
                'requests_made': int,
                'daily_limit': int,
                'percentage_used': float,
                'warning_level': str or None,
                'should_warn': bool
            }
        """
        remaining = self.data['requests_remaining']
        made = self.data['requests_made']
        limit = self.data['daily_limit']

        percentage_used = (made / limit * 100) if limit > 0 else 0

        # Determine warning level
        warning_level = None
        should_warn = False

        for threshold, level in sorted(self.THRESHOLDS.items(), reverse=True):
            if remaining <= threshold:
                warning_level = level
                # Only warn if we haven't shown this level yet
                if threshold not in self.data['warnings_shown']:
                    should_warn = True
                    self.data['warnings_shown'].append(threshold)
                    self._save_cache()
                break

        return {
            'requests_remaining': remaining,
            'requests_made': made,
            'daily_limit': limit,
            'percentage_used': round(percentage_used, 1),
            'warning_level': warning_level,
            'should_warn': should_warn
        }

    def check_before_analysis(self, estimated_requests):
        """
        Check if we have enough requests before starting analysis

        Args:
            estimated_requests: Number of requests needed for this analysis

        Returns:
            dict: {
                'can_proceed': bool,
                'status': dict,
                'message': str
            }
        """
        status = self.get_status()
        remaining = status['requests_remaining']

        can_proceed = remaining >= estimated_requests

        if not can_proceed:
            message = (
                f"❌ Insufficient requests remaining!\n"
                f"   Estimated needed: {estimated_requests}\n"
                f"   Available: {remaining}\n"
                f"   Please wait for rate limit reset (midnight UTC)"
            )
        elif status['warning_level']:
            message = self._format_warning_message(status)
        else:
            message = f"✅ {remaining:,} requests remaining ({status['percentage_used']}% used)"

        return {
            'can_proceed': can_proceed,
            'status': status,
            'message': message
        }

    def _format_warning_message(self, status):
        """Format warning message based on severity level"""
        remaining = status['requests_remaining']
        level = status['warning_level']

        emoji_map = {
            'INFO': 'ℹ️',
            'CAUTION': '⚠️',
            'WARNING': '🚨',
            'CRITICAL': '🛑'
        }

        emoji = emoji_map.get(level, 'ℹ️')

        message = (
            f"{emoji} Rate Limit {level}\n"
            f"   Requests remaining: {remaining:,} / {status['daily_limit']:,}\n"
            f"   Usage: {status['percentage_used']}%\n"
        )

        if level == 'CRITICAL':
            message += "   🛑 STOP SOON! Very close to limit!\n"
        elif level == 'WARNING':
            message += "   🚨 Be careful! Running low on requests\n"
        elif level == 'CAUTION':
            message += "   ⚠️ Monitor your usage\n"

        message += f"   Reset: Midnight UTC"

        return message

    def reset(self):
        """Manually reset counter (for testing or manual reset)"""
        self.data = self._create_new_day_data()
        self._save_cache()
        print("✅ Rate limit counter reset")


# Test the rate limit monitor
if __name__ == "__main__":
    print("="*100)
    print("🔍 RATE LIMIT MONITOR TEST")
    print("="*100 + "\n")

    monitor = RateLimitMonitor(cache_file='test_rate_limit.json')

    print("📊 Initial Status:")
    status = monitor.get_status()
    print(f"   Remaining: {status['requests_remaining']:,}")
    print(f"   Made: {status['requests_made']:,}")
    print(f"   Usage: {status['percentage_used']}%")

    print("\n🧪 Simulating API calls...")

    # Simulate using requests
    monitor.data['requests_made'] = 9500
    monitor.data['requests_remaining'] = 500
    monitor._save_cache()

    print("\n📊 After 9500 requests:")
    result = monitor.check_before_analysis(estimated_requests=100)
    print(result['message'])

    # Simulate approaching limit
    monitor.data['requests_made'] = 9950
    monitor.data['requests_remaining'] = 50
    monitor.data['warnings_shown'] = []  # Clear warnings for testing
    monitor._save_cache()

    print("\n📊 After 9950 requests:")
    result = monitor.check_before_analysis(estimated_requests=100)
    print(result['message'])
    print(f"   Can proceed: {result['can_proceed']}")

    # Clean up test file
    if os.path.exists('test_rate_limit.json'):
        os.remove('test_rate_limit.json')

    print("\n" + "="*100)
    print("✅ Rate Limit Monitor Test Complete")
    print("="*100)
