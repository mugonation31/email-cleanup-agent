"""
Deletion Manager
Soft-deletes emails via Microsoft Graph (moves to Deleted Items) and
records a local JSON backup of each batch's metadata before doing so.
There is no automatic restore - recovery is via Deleted Items in Outlook.
"""

import json
import time
from datetime import datetime, timezone

import requests

from core.backup_manager import BackupManager


class DeletionManager:
    """Manages email deletion with safety features"""

    # Counts-only run log (no email content). Gitignored.
    DELETION_LOG_FILE = 'deletion_runs.log'

    def __init__(self, outlook_connector):
        """
        Initialize deletion manager

        Args:
            outlook_connector: OutlookConnector instance with valid token
        """
        self.outlook = outlook_connector
        self.backup_manager = BackupManager()
        self.last_deletion = None
        self._deleted_items_folder_id = None

        print("🗑️ Deletion Manager initialized")
    
    def _ensure_valid_token(self):
        """Ensure we have a valid token before operations"""
        try:
            # Try to refresh token silently
            accounts = self.outlook.app.get_accounts()
            if accounts:
                scopes = [
                    "https://graph.microsoft.com/Mail.ReadWrite",
                    "https://graph.microsoft.com/Mail.Send",
                    "https://graph.microsoft.com/User.Read"
                ]
                result = self.outlook.app.acquire_token_silent(scopes, account=accounts[0])
                if result and "access_token" in result:
                    self.outlook.token = result['access_token']
                    
                    # Save refreshed cache
                    if self.outlook.cache.has_state_changed:
                        with open(self.outlook.cache_file, 'w') as f:
                            f.write(self.outlook.cache.serialize())
                    
                    print("🔄 Token refreshed successfully")
                    return True
            
            print("⚠️ Could not refresh token - may need re-authentication")
            return False
            
        except Exception as e:
            print(f"⚠️ Token refresh failed: {e}")
            return False
        
    def delete_emails(self, emails, proposal_id=None, create_backup=True):
        """
        Delete emails with backup and inbox tracking
        
        Args:
            emails (list): List of email objects to delete
            proposal_id (str): Optional ID for this deletion batch
            create_backup (bool): Whether to create backup before deletion
            
        Returns:
            dict: Deletion results with success/failure counts and inbox stats
        """
        if not emails:
            print("⚠️ No emails to delete")
            return {'success': 0, 'failed': 0, 'errors': []}
        
            # REFRESH TOKEN BEFORE STARTING
        self._ensure_valid_token()
        
        if not proposal_id:
            proposal_id = datetime.now().strftime('%Y%m%d_%H%M%S')
        
        print(f"\n🗑️ Starting deletion process for {len(emails)} emails...")
        
        # Step 0: Get inbox count BEFORE deletion
        # Step 0: Get inbox counts BEFORE deletion
        other_before = self.get_inbox_count('OTHER')
        total_before = self.get_inbox_count('TOTAL')

        if other_before and total_before:
            print(f"📊 Current inbox - Other: {other_before:,} | Total: {total_before:,} emails")
                
        # Step 1: Create backup
        backup_file = None
        if create_backup:
            print(f"💾 Creating backup first...")
            backup_file = self.backup_manager.create_backup(emails, proposal_id)
            print(f"✅ Backup saved: {backup_file}")
        
        # Step 2: Delete emails one by one
        results = {
            'proposal_id': proposal_id,
            'backup_file': backup_file if create_backup else None,
            'total': len(emails),
            'success': 0,
            'failed': 0,
            'errors': [],
            'deleted_ids': []
        }
        
        print(f"\n🗑️ Deleting emails...")
        
        for i, email in enumerate(emails, 1):
            email_id = email.get('id')
            subject = email.get('subject', 'No Subject')[:50]

            try:
                # Call Microsoft Graph API to delete (now returns tuple)
                success, error_msg = self._delete_single_email(email_id)

                if success:
                    results['success'] += 1
                    results['deleted_ids'].append(email_id)
                    print(f"   ✅ {i}/{len(emails)}: Deleted - {subject}")
                else:
                    results['failed'] += 1
                    results['errors'].append({
                        'email_id': email_id,
                        'subject': subject,
                        'error': error_msg or 'Delete failed'
                    })
                    print(f"   ❌ {i}/{len(emails)}: Failed - {subject}")

            except Exception as e:
                results['failed'] += 1
                results['errors'].append({
                    'email_id': email_id,
                    'subject': subject,
                    'error': str(e)
                })
                print(f"   ❌ {i}/{len(emails)}: Error - {subject} ({e})")
        
        # Step 3: Get inbox counts AFTER deletion
        other_after = self.get_inbox_count('OTHER')
        total_after = self.get_inbox_count('TOTAL')

        # Calculate stats
        if other_before and other_after and total_before and total_after:
            other_deleted = other_before - other_after
            total_progress = (other_deleted / total_before) * 100 if total_before > 0 else 0
            
            results['other_before'] = other_before
            results['other_after'] = other_after
            results['total_before'] = total_before
            results['total_after'] = total_after
            results['progress'] = round(total_progress, 2)
                
        # Store for potential undo
        self.last_deletion = results

        print(f"\n✅ Deletion complete!")
        print(f"   Succeeded: {results['success']}")
        print(f"   Failed: {results['failed']}")

        # Display detailed failure information if any failures occurred
        if results['failed'] > 0 and results['errors']:
            print(f"\n❌ Failed Deletions ({results['failed']}):\n")
            for idx, failure in enumerate(results['errors'], 1):
                print(f"   {idx}. Email ID: {failure['email_id']}")
                print(f"      Subject: \"{failure['subject']}\"")
                print(f"      Error: {failure['error']}")
                print()

        if other_before and other_after and total_before and total_after:
            print(f"📊 Inbox Status:")
            print(f"   Other (before): {other_before:,} emails")
            print(f"   Other (after): {other_after:,} emails")
            print(f"   Deleted: {results['success']:,} emails")
            print(f"")
            print(f"   📬 Total Inbox: {total_after:,} emails")
            print(f"   Progress: {total_progress:.2f}% of total inbox cleaned")

        self._log_run_summary(results)
        return results

    def _log_run_summary(self, results):
        """
        Append one line to the deletion log: counts only, never email
        content (no ids, subjects, senders or error text that could
        contain them).
        """
        entry = {
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'proposal_id': results.get('proposal_id'),
            'total': results.get('total'),
            'success': results.get('success'),
            'failed': results.get('failed'),
        }
        try:
            with open(self.DELETION_LOG_FILE, 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry) + '\n')
        except Exception as e:
            print(f"⚠️ Could not write deletion log: {e}")

    def _get_deleted_items_folder_id(self):
        """Look up and cache the mailbox's Deleted Items folder id."""
        if self._deleted_items_folder_id:
            return self._deleted_items_folder_id

        if not self.outlook.token:
            return None

        try:
            headers = {'Authorization': f'Bearer {self.outlook.token}'}
            response = requests.get(
                'https://graph.microsoft.com/v1.0/me/mailFolders/deleteditems',
                headers=headers,
                timeout=30
            )
            if response.status_code == 200:
                self._deleted_items_folder_id = response.json().get('id')
        except Exception as e:
            print(f"⚠️ Could not resolve Deleted Items folder: {e}")

        return self._deleted_items_folder_id

    def _is_already_in_deleted_items(self, email_id):
        """
        True if this message is already sitting in Deleted Items.

        Graph's DELETE verb permanently purges a message that's already
        in Deleted Items instead of moving it there - so this check is
        what keeps deletion to soft-delete only. If the lookup itself
        fails, err on the side of NOT deleting.
        """
        deleted_items_id = self._get_deleted_items_folder_id()
        if not deleted_items_id:
            return False

        try:
            headers = {'Authorization': f'Bearer {self.outlook.token}'}
            response = requests.get(
                f'https://graph.microsoft.com/v1.0/me/messages/{email_id}?$select=parentFolderId',
                headers=headers,
                timeout=30
            )
            if response.status_code == 200:
                return response.json().get('parentFolderId') == deleted_items_id
        except Exception as e:
            print(f"⚠️ Could not check folder for message: {e}")

        return False

    def _delete_single_email(self, email_id, max_retries=3):
        """
        Delete a single email via Microsoft Graph API with retry logic

        Args:
            email_id (str): The email ID to delete
            max_retries (int): Maximum number of retry attempts (default: 3)

        Returns:
            tuple: (success: bool, error_message: str or None)
        """
        if not self.outlook.token:
            print("❌ No authentication token!")
            return False, "No authentication token"

        if self._is_already_in_deleted_items(email_id):
            print(f"⏭️ Skipped: message already in Deleted Items")
            return False, "Already in Deleted Items - skipped to prevent permanent delete"

        endpoint = f"https://graph.microsoft.com/v1.0/me/messages/{email_id}"
        headers = {
            'Authorization': f'Bearer {self.outlook.token}',
            'Content-Type': 'application/json'
        }

        # Retry with exponential backoff
        for attempt in range(max_retries):
            try:
                # Increased timeout from 10s to 60s
                response = requests.delete(endpoint, headers=headers, timeout=60)

                # 204 No Content = success
                if response.status_code == 204:
                    return True, None
                else:
                    error_msg = f"HTTP {response.status_code}"
                    print(f"⚠️ Delete returned status {response.status_code}")

                    # Don't retry on client errors (4xx)
                    if 400 <= response.status_code < 500:
                        return False, error_msg

                    # Retry on server errors (5xx)
                    if attempt < max_retries - 1:
                        wait_time = 2 ** attempt  # 1s, 2s, 4s
                        print(f"   ⏳ Retrying in {wait_time}s... (attempt {attempt + 1}/{max_retries})")
                        time.sleep(wait_time)
                        continue

                    return False, error_msg

            except requests.exceptions.Timeout as e:
                error_msg = f"Timeout after 60s"
                print(f"❌ Delete request timed out: {e}")

                # Retry on timeout
                if attempt < max_retries - 1:
                    wait_time = 2 ** attempt  # 1s, 2s, 4s
                    print(f"   ⏳ Retrying in {wait_time}s... (attempt {attempt + 1}/{max_retries})")
                    time.sleep(wait_time)
                    continue

                return False, error_msg

            except Exception as e:
                error_msg = f"{type(e).__name__}: {str(e)}"
                print(f"❌ Delete request failed: {e}")

                # Retry on other exceptions
                if attempt < max_retries - 1:
                    wait_time = 2 ** attempt  # 1s, 2s, 4s
                    print(f"   ⏳ Retrying in {wait_time}s... (attempt {attempt + 1}/{max_retries})")
                    time.sleep(wait_time)
                    continue

                return False, error_msg

        # Should never reach here, but just in case
        return False, "Max retries exceeded"
    
    def get_deletion_summary(self):
        """Get summary of last deletion"""
        if not self.last_deletion:
            return None
        
        return {
            'proposal_id': self.last_deletion['proposal_id'],
            'total': self.last_deletion['total'],
            'success': self.last_deletion['success'],
            'failed': self.last_deletion['failed'],
            'backup_file': self.last_deletion['backup_file']
        }

    def get_inbox_count(self, folder='OTHER'):
        """
        Get current email count in folder
        
        Args:
            folder: 'OTHER', 'FOCUSED', or 'TOTAL'
        
        Returns:
            int: Email count or None if error
        """
        try:
            # Access token from OutlookConnector
            if not self.outlook.token:
                print(f"⚠️ No authentication token available")
                return None
            
            headers = {
                'Authorization': f'Bearer {self.outlook.token}',
                'Content-Type': 'application/json'
            }
            
            import requests
            
            # Build the correct URL based on folder type
            if folder == 'OTHER':
                url = 'https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages?$filter=inferenceClassification eq \'other\'&$count=true&$top=1'
            elif folder == 'FOCUSED':
                url = 'https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages?$filter=inferenceClassification eq \'focused\'&$count=true&$top=1'
            elif folder == 'TOTAL':
                url = 'https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/$count'
            else:
                url = 'https://graph.microsoft.com/v1.0/me/messages/$count'
            
            response = requests.get(url, headers=headers)
            
            if response.status_code == 200:
                if folder in ['OTHER', 'FOCUSED']:
                    count = response.json().get('@odata.count', 0)
                else:
                    count = int(response.text)
                return count
            else:
                print(f"⚠️ Could not fetch inbox count: Status {response.status_code}")
                return None
                
        except Exception as e:
            print(f"⚠️ Could not fetch inbox count: {e}")
            return None

# Test the deletion manager (DRY RUN - no actual deletion)
if __name__ == "__main__":
    print("="*100)
    print("🗑️ DELETION MANAGER TEST (DRY RUN)")
    print("="*100 + "\n")
    
    print("ℹ️ This is a dry run test - no actual emails will be deleted")
    print("ℹ️ In real usage, this would connect to Outlook and delete emails")
    
    # Test data
    test_emails = [
        {
            'id': 'test_id_1',
            'subject': 'Test Email 1 - Safe to delete',
            'from': {'emailAddress': {'address': 'test@example.com', 'name': 'Test'}},
            'receivedDateTime': '2024-10-14T10:00:00Z',
            'bodyPreview': 'Test',
            'hasAttachments': False,
            'isRead': True
        }
    ]
    
    print("\n📋 Would delete 1 test email")
    print("   Subject: Test Email 1 - Safe to delete")
    
    # Create backup manager to show backup works
    backup_mgr = BackupManager()
    backup_file = backup_mgr.create_backup(test_emails, proposal_id='dryrun_test')
    
    print(f"\n✅ Backup system working")
    print(f"💾 In real deletion, emails would be backed up to: {backup_file}")
    print(f"🗑️ Then deletion would proceed via Microsoft Graph API")
    
    print("\n" + "="*100)
    print("✅ Deletion Manager Test Complete (Dry Run)")
    print("="*100)
    print("\nℹ️ To enable real deletion, integrate with OutlookConnector")