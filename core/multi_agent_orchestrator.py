"""
Multi-Agent Orchestrator using LangGraph
Coordinates all email analysis agents in a unified workflow
"""

import operator
from typing import Annotated, Sequence, TypedDict

from langgraph.graph import END, StateGraph

from agents.classifier_agent import ClassifierAgent
from agents.document_preservation_agent import DocumentPreservationAgent
from agents.spam_detector_agent import SpamDetectorAgent
from agents.unwanted_agent import UnwantedAgent
from utils.rate_limit_monitor import RateLimitMonitor


# Define the state that will be passed between agents
class EmailAnalysisState(TypedDict):
    """State schema for email analysis workflow"""
    
    # Input
    email: dict  # The email being analyzed
    
    # Agent results
    document_analysis: dict  # From Document Preservation Agent
    classification: dict  # From Classifier Agent
    spam_analysis: dict  # From Spam Detector Agent
    unwanted_analysis: dict  # From Unwanted Agent
    
    # Final decision
    final_decision: str  # "preserve", "delete", "review"
    confidence: str  # "high", "medium", "low"
    reasoning_chain: Annotated[Sequence[str], operator.add]  # Track all reasoning
    

class MultiAgentOrchestrator:
    """Orchestrates multiple email analysis agents using LangGraph"""
    
    def __init__(self):
        """Initialize all agents and build the workflow graph"""

        # Initialize all agents
        print("🤖 Initializing agents...")
        self.doc_agent = DocumentPreservationAgent()
        self.classifier = ClassifierAgent()
        self.spam_detector = SpamDetectorAgent()
        self.unwanted_agent = UnwantedAgent()

        # Initialize rate limit monitor
        self.rate_monitor = RateLimitMonitor()

        # Build the workflow graph
        self.workflow = self._build_graph()
        self.app = self.workflow.compile()

        print("✅ Multi-agent orchestrator ready!")
        if self.doc_agent.vip_emails:
            print(f"🔒 VIP Protection: {len(self.doc_agent.vip_emails)} email(s)")
    
    def _build_graph(self):
        """Build the LangGraph workflow"""
        
        # Create the graph
        workflow = StateGraph(EmailAnalysisState)
        
        # Add agent nodes
        workflow.add_node("document_agent", self._document_node)
        workflow.add_node("classifier", self._classifier_node)
        workflow.add_node("spam_detector", self._spam_node)
        workflow.add_node("unwanted_agent", self._unwanted_node)
        workflow.add_node("decision_maker", self._decision_node)
        
        # Define the workflow edges (order of execution)
        workflow.set_entry_point("document_agent")
        
        # Sequential workflow:
        # Document Agent → Classifier → Spam Detector → Unwanted → Decision
        workflow.add_edge("document_agent", "classifier")
        workflow.add_edge("classifier", "spam_detector")
        workflow.add_edge("spam_detector", "unwanted_agent")
        workflow.add_edge("unwanted_agent", "decision_maker")
        workflow.add_edge("decision_maker", END)
        
        return workflow
    
    def _document_node(self, state: EmailAnalysisState) -> EmailAnalysisState:
        """Node for Document Preservation Agent"""
        email = state["email"]
        
        analysis = self.doc_agent.analyze_email(email)
        
        # Add reasoning to chain
        decision = "PRESERVE" if analysis['should_preserve'] else "DON'T PRESERVE"
        reasoning = f"📄 Document Agent: {decision}"
        if analysis.get('reasoning'):
            reasoning += f" - {analysis['reasoning']}"
        
        return {
            **state,
            "document_analysis": analysis,
            "reasoning_chain": [reasoning]
        }
    
    def _classifier_node(self, state: EmailAnalysisState) -> EmailAnalysisState:
        """Node for Classifier Agent"""
        email = state["email"]
        
        classification = self.classifier.classify_email(email)
        
        # Add reasoning to chain
        category_icons = {
            'urgent': '🚨', 'personal': '📧', 'newsletter': '📰',
            'promotional': '🛍️', 'informational': '📋', 'spam': '⚠️'
        }
        icon = category_icons.get(classification['category'], '📧')
        reasoning = f"{icon} Classifier: {classification['category'].upper()} ({classification['confidence']})"
        
        return {
            **state,
            "classification": classification,
            "reasoning_chain": [reasoning]
        }
    
    def _spam_node(self, state: EmailAnalysisState) -> EmailAnalysisState:
        """Node for Spam Detector Agent"""
        email = state["email"]
        
        spam_analysis = self.spam_detector.detect_spam(email)
        
        # Add reasoning to chain
        if spam_analysis['is_spam']:
            reasoning = f"⚠️ Spam Detector: SPAM ({spam_analysis['spam_score']}/100)"
        else:
            reasoning = f"✅ Spam Detector: LEGITIMATE ({spam_analysis['spam_score']}/100)"
        
        return {
            **state,
            "spam_analysis": spam_analysis,
            "reasoning_chain": [reasoning]
        }
    
    def _unwanted_node(self, state: EmailAnalysisState) -> EmailAnalysisState:
        """Node for Unwanted Email Agent"""
        email = state["email"]
        
        unwanted_analysis = self.unwanted_agent.analyze_unwanted(email)
        
        # Add reasoning to chain
        age_days = unwanted_analysis.get('indicators', {}).get('age_days', 0)
        if unwanted_analysis['is_unwanted']:
            reasoning = f"🗑️ Unwanted Agent: UNWANTED (score: {unwanted_analysis['unwanted_score']}/100, age: {age_days} days)"
        else:
            reasoning = f"✅ Unwanted Agent: WANTED (score: {unwanted_analysis['unwanted_score']}/100)"
        
        return {
            **state,
            "unwanted_analysis": unwanted_analysis,
            "reasoning_chain": [reasoning]
        }
    
    def _decision_node(self, state: EmailAnalysisState) -> EmailAnalysisState:
        """
        The Judge: Makes final decision based on all agent inputs
        """
        doc_analysis = state["document_analysis"]
        classification = state["classification"]
        spam_analysis = state["spam_analysis"]
        unwanted_analysis = state["unwanted_analysis"]
        email = state["email"]
        
        # Calculate email age
        received_date = email.get('receivedDateTime', '')
        age_days = 0
        try:
            from datetime import datetime, timezone
            email_date = datetime.fromisoformat(received_date.replace('Z', '+00:00'))
            age_days = (datetime.now(timezone.utc) - email_date).days
        except:
            age_days = 0
        
        # AGE THRESHOLD: 6 years = 2190 days
        AGE_THRESHOLD = 2190
        
        # Detect social media emails
        def is_social_media(email):
            """Check if email is from social media platforms"""
            sender = email.get('from', {}).get('emailAddress', {}).get('address', '').lower()
            subject = email.get('subject', '').lower()
            
            social_platforms = [
                'linkedin.com', 'facebook.com', 'facebookmail.com', 
                'instagram.com', 'twitter.com', 'x.com',
                'tiktok.com', 'snapchat.com', 'pinterest.com'
            ]
            
            social_keywords = [
                'tagged you', 'mentioned you', 'liked your', 'commented on',
                'new connection', 'invitation to connect', 'viewed your profile',
                'friend request', 'group invitation', 'event invitation',
                'retweeted', 'replied to your tweet', 'followed you'
            ]
            
            # Check sender domain
            for platform in social_platforms:
                if platform in sender:
                    return True
            
            # Check subject for social media keywords
            for keyword in social_keywords:
                if keyword in subject:
                    return True
            
            return False
        
        # Detect unwanted financial emails
        def is_unwanted_financial(email, age_days):
            """Check for mortgage quotes and old insurance quotes"""
            subject = email.get('subject', '').lower()
            body = email.get('bodyPreview', '').lower()
            sender = email.get('from', {}).get('emailAddress', {}).get('address', '').lower()
            has_attachments = email.get('hasAttachments', False)
            
            # Mortgage detection - always delete
            mortgage_keywords = [
                'mortgage', 'home loan', 'remortgage', 'mortgage rate',
                'mortgage quote', 'mortgage offer', 'mortgage broker',
                'property loan', 'first time buyer'
            ]
            
            for keyword in mortgage_keywords:
                if keyword in subject or keyword in body:
                    return {'delete': True, 'reason': 'Mortgage-related email (user has no mortgage)'}
            
            # Insurance detection - delete if old AND no attachments
            insurance_keywords = [
                'insurance quote', 'insurance price', 'insurance offer',
                'car insurance', 'home insurance', 'travel insurance',
                'life insurance', 'insurance renewal', 'insurance comparison',
                'compare insurance', 'insurance deals', 'cheaper insurance'
            ]
            
            # Actual policy indicators (keep these)
            policy_keywords = [
                'policy document', 'certificate of insurance', 'policy number',
                'claim reference', 'policy schedule', 'policy confirmation',
                'your policy', 'insurance certificate'
            ]
            
            # Check if it's a real policy document
            is_real_policy = any(keyword in subject or keyword in body for keyword in policy_keywords)
            
            # Check if it's an insurance marketing/quote
            is_insurance_marketing = any(keyword in subject or keyword in body for keyword in insurance_keywords)
            
            # Delete if: insurance marketing AND (old OR no attachments)
            if is_insurance_marketing and not is_real_policy:
                # 4 years = 1460 days
                if age_days >= 1460 or not has_attachments:
                    return {
                        'delete': True, 
                        'reason': f'Old insurance quote/marketing ({age_days} days old, has_attachments={has_attachments})'
                    }
            
            return {'delete': False}

        # Decision logic
        final_decision = "review"  # Default to review
        confidence = "medium"
        reasons = []

        # Check if it's social media
        is_social = is_social_media(email)
        
        # Check for unwanted financial emails
        financial_check = is_unwanted_financial(email, age_days)
        
        # Rule 0: UNWANTED FINANCIAL - Mortgage always, old insurance without attachments
        if financial_check['delete']:
            final_decision = "delete"
            confidence = "high"
            reasons.append(financial_check['reason'])
        
        # Rule 1: OLD SOCIAL MEDIA - Delete even if classified as personal
        elif age_days >= AGE_THRESHOLD and is_social:
            final_decision = "delete"
            confidence = "high"
            reasons.append(f"Old social media notification ({age_days} days old / {age_days/365:.1f} years) - expired content")
        
        # Rule 2: Personal emails (non-social) → Always preserve
        elif classification['category'] == 'personal' and not is_social:
            final_decision = "preserve"
            confidence = classification['confidence']
            reasons.append(f"Classifier: Personal email (not social media)")
        
        # Rule 3: AGE THRESHOLD - Override document preservation for old promotional/newsletter content
        elif age_days >= AGE_THRESHOLD:
            # Old email - check if it's promotional/newsletter
            if classification['category'] in ['promotional', 'newsletter', 'informational']:
                # Even if doc agent says preserve, old promos/newsletters should be deleted
                final_decision = "delete"
                confidence = "high"
                reasons.append(f"Email is {age_days} days old ({age_days/365:.1f} years) and promotional/newsletter - expired content")
            elif doc_analysis['should_preserve']:
                # Important document that's old - keep it (bills, receipts, contracts)
                final_decision = "preserve"
                confidence = "high"
                reasons.append(f"Important document ({age_days} days old but still relevant)")
            else:
                # Old and not important
                final_decision = "delete"
                confidence = "high"
                reasons.append(f"Email is {age_days} days old (over {AGE_THRESHOLD} day threshold)")
        
        # Rule 4: Document Agent says PRESERVE (for recent emails)
        elif doc_analysis['should_preserve']:
            final_decision = "preserve"
            confidence = doc_analysis['confidence']
            reasons.append("Document Agent: Important document detected")
        
        # Rule 5: Spam detected → Review (don't auto-delete spam, human should verify)
        elif spam_analysis['is_spam']:
            final_decision = "review"
            confidence = spam_analysis['confidence']
            reasons.append(f"Spam Detector: Spam/phishing detected ({spam_analysis['spam_score']}/100)")
        
        # Rule 6: Urgent → Preserve
        elif classification['category'] == 'urgent':
            final_decision = "preserve"
            confidence = classification['confidence']
            reasons.append(f"Classifier: Urgent email")
        
        # Rule 7: Unwanted + Not important → Delete
        elif unwanted_analysis['is_unwanted'] and not doc_analysis['should_preserve']:
            # Only auto-delete if high confidence
            if unwanted_analysis['confidence'] == 'high' and classification['category'] in ['newsletter', 'promotional', 'informational']:
                final_decision = "delete"
                confidence = "high"
                reasons.append(f"Unwanted Agent: Old unwanted email ({unwanted_analysis['unwanted_score']}/100)")
            else:
                final_decision = "review"
                confidence = "medium"
                reasons.append("Unwanted but needs human review")
        
        # Rule 8: Low confidence from any agent → Review
        elif any([
            doc_analysis['confidence'] == 'low',
            classification['confidence'] == 'low',
            spam_analysis['confidence'] == 'low',
            unwanted_analysis['confidence'] == 'low'
        ]):
            final_decision = "review"
            confidence = "low"
            reasons.append("Low confidence from one or more agents")
        
        # Rule 9: Everything else → Preserve (safe default)
        else:
            final_decision = "preserve"
            confidence = "medium"
            reasons.append("No strong indicators for deletion")
        
        # Add final decision to reasoning chain
        decision_icons = {
            'preserve': '🛡️',
            'delete': '🗑️',
            'review': '👁️'
        }
        icon = decision_icons.get(final_decision, '❓')
        age_info = f" | Age: {age_days} days ({age_days/365:.1f} years)" if age_days > 0 else ""
        social_tag = " | 📱 Social Media" if is_social else ""
        reasoning = f"{icon} FINAL DECISION: {final_decision.upper()} ({confidence} confidence){age_info}{social_tag} - {' | '.join(reasons)}"
        
        return {
            **state,
            "final_decision": final_decision,
            "confidence": confidence,
            "reasoning_chain": [reasoning]
        }
    
    def analyze_email(self, email):
        """
        Analyze a single email through the multi-agent workflow
        
        Args:
            email (dict): Email object
            
        Returns:
            dict: Complete analysis with all agent results and final decision
        """
        # Initialize state
        initial_state = {
            "email": email,
            "document_analysis": {},
            "classification": {},
            "spam_analysis": {},
            "unwanted_analysis": {},
            "final_decision": "",
            "confidence": "",
            "reasoning_chain": []
        }
        
        # Run through the workflow
        final_state = self.app.invoke(initial_state)
        
        return final_state
    
    def batch_analyze(self, emails, checkpoint_file='analysis_checkpoint.json'):
        """
        Analyze emails with fast filtering and parallel processing

        Args:
            emails (list): List of email objects
            checkpoint_file (str): File to save progress for crash recovery

        Returns:
            dict: Results grouped by final decision
        """
        import json
        import os
        import time
        from concurrent.futures import ThreadPoolExecutor

        from utils.rule_based_filter import RuleBasedFilter

        fast_filter = RuleBasedFilter()

        results = {
            'preserve': [],
            'delete': [],
            'review': []
        }

        # Load checkpoint if exists
        start_index = 0
        if os.path.exists(checkpoint_file):
            try:
                with open(checkpoint_file, 'r') as f:
                    checkpoint = json.load(f)
                    results = checkpoint.get('results', results)
                    start_index = checkpoint.get('last_index', 0)
                    print(f"📂 Resuming from checkpoint: {start_index} emails already processed")
            except Exception as e:
                print(f"⚠️ Could not load checkpoint: {e}")

        total = len(emails)
        print(f"\n⚡ Analyzing {total} emails with fast filtering + parallel processing...\n")

        # Check rate limit before starting (estimate 70% will need AI based on 30% fast-filter)
        estimated_ai_requests = int(total * 0.4)  # Estimate 40% will need AI (conservative)
        rate_check = self.rate_monitor.check_before_analysis(estimated_ai_requests)

        # Display rate limit status
        print(rate_check['message'])
        print()

        if not rate_check['can_proceed']:
            # Not enough requests - return early with error
            return {
                'error': 'rate_limit_exceeded',
                'message': rate_check['message'],
                'preserve': [],
                'delete': [],
                'review': []
            }

        # Process in batches for parallel execution
        BATCH_SIZE = 20  # Process 20 emails at once

        def analyze_single(email):
            """Analyze single email with fast filter first"""
            try:
                # Try fast filter first (instant decision)
                needs_ai, quick_result = fast_filter.quick_decision(email)

                if not needs_ai:
                    # Fast filtered - instant decision, no AI needed
                    return {
                        'email': email,
                        'analysis': quick_result
                    }

                # Needs AI analysis - run through full multi-agent workflow
                analysis = self.analyze_email(email)

                # Note: Rate limit tracking removed from parallel processing to avoid thread contention
                # Rate limit is checked before analysis starts, which is sufficient

                return {
                    'email': email,
                    'analysis': analysis
                }
            except Exception as e:
                # Error - mark for review
                return {
                    'email': email,
                    'analysis': {
                        'final_decision': 'review',
                        'confidence': 'low',
                        'reasoning_chain': [f'⚠️ Analysis error: {str(e)[:100]}'],
                        'fast_filtered': False
                    }
                }

        # Process emails in parallel batches
        start_time = time.time()

        with ThreadPoolExecutor(max_workers=20) as executor:
            for batch_start in range(start_index, total, BATCH_SIZE):
                batch_end = min(batch_start + BATCH_SIZE, total)
                batch = emails[batch_start:batch_end]

                batch_start_time = time.time()

                # Process batch in parallel
                batch_results = list(executor.map(analyze_single, batch))

                batch_time = time.time() - batch_start_time

                # Store results
                for email_info in batch_results:
                    decision = email_info['analysis']['final_decision']
                    results[decision].append(email_info)

                # Progress update
                current = batch_end
                elapsed = time.time() - start_time
                emails_per_sec = current / elapsed if elapsed > 0 else 0
                eta_seconds = (total - current) / emails_per_sec if emails_per_sec > 0 else 0
                eta_minutes = eta_seconds / 60

                print(f"   📊 Progress: {current}/{total} ({(current/total)*100:.1f}%) | "
                      f"Speed: {emails_per_sec:.1f} emails/sec | "
                      f"ETA: {eta_minutes:.1f} min")
                print(f"   Stats: 🛡️ Preserve: {len(results['preserve'])} | "
                      f"🗑️ Delete: {len(results['delete'])} | "
                      f"👁️ Review: {len(results['review'])}")

                # Show fast filter stats
                filter_stats = fast_filter.get_stats()
                print(f"   ⚡ Fast filtered: {filter_stats['fast_filtered']} ({filter_stats['fast_filter_percentage']:.1f}%) | "
                      f"🤖 AI analyzed: {filter_stats['needs_ai']}\n")

                # Save checkpoint every 100 emails
                if current % 100 == 0:
                    try:
                        with open(checkpoint_file, 'w') as f:
                            json.dump({'last_index': current, 'results': results}, f)
                        print(f"   💾 Checkpoint saved at {current} emails\n")
                    except Exception as e:
                        print(f"   ⚠️ Could not save checkpoint: {e}\n")

        # Final stats
        total_time = time.time() - start_time
        final_stats = fast_filter.get_stats()

        # Cleanup checkpoint
        try:
            if os.path.exists(checkpoint_file):
                os.remove(checkpoint_file)
        except:
            pass

        print(f"\n✅ Analysis complete in {total_time/60:.1f} minutes!")
        print(f"   Total emails: {total}")
        print(f"   Speed: {total/total_time:.1f} emails/second")
        print(f"\n   ⚡ Fast filtered: {final_stats['fast_filtered']} ({final_stats['fast_filter_percentage']:.1f}%)")
        print(f"   🤖 AI analyzed: {final_stats['needs_ai']} ({100 - final_stats['fast_filter_percentage']:.1f}%)")
        print(f"\n   🛡️ Preserve: {len(results['preserve'])} | "
              f"🗑️ Delete: {len(results['delete'])} | "
              f"👁️ Review: {len(results['review'])}\n")

        return results
        


# Test the orchestrator
if __name__ == "__main__":
    print("="*100)
    print("🎭 MULTI-AGENT ORCHESTRATOR - Test with LangGraph")
    print("="*100 + "\n")
    
    from datetime import datetime, timedelta
    
    today = datetime.now()
    
    # Test emails covering different scenarios
    test_emails = [
        {
            'subject': 'PAYSLIP - March 2024',
            'from': {'emailAddress': {'address': 'payroll@company.com', 'name': 'Payroll'}},
            'bodyPreview': 'Your payslip for March is attached.',
            'receivedDateTime': (today - timedelta(days=30)).isoformat(),
            'isRead': True,
            'hasAttachments': True
        },
        {
            'subject': 'Weekly Newsletter - Tech Updates',
            'from': {'emailAddress': {'address': 'news@techcrunch.com', 'name': 'TechCrunch'}},
            'bodyPreview': 'Top stories this week. Unsubscribe anytime.',
            'receivedDateTime': (today - timedelta(days=1000)).isoformat(),  # Old
            'isRead': False
        },
        {
            'subject': 'URGENT: Account verification required',
            'from': {'emailAddress': {'address': 'security@paypa1.com', 'name': 'PayPal'}},
            'bodyPreview': 'Your account will be suspended. Click here now!',
            'receivedDateTime': (today - timedelta(days=2)).isoformat(),
            'isRead': False
        },
        {
            'subject': 'Meeting tomorrow at 2pm',
            'from': {'emailAddress': {'address': 'colleague@work.com', 'name': 'Sarah'}},
            'bodyPreview': 'Can we discuss the project? See you tomorrow.',
            'receivedDateTime': (today - timedelta(days=1)).isoformat(),
            'isRead': True
        },
        {
            'subject': 'Your O2 bill is ready',
            'from': {'emailAddress': {'address': 'billing@o2.co.uk', 'name': 'O2'}},
            'bodyPreview': 'Your latest bill is available.',
            'receivedDateTime': (today - timedelta(days=15)).isoformat(),
            'isRead': True
        }
    ]
    
    # Create orchestrator and analyze
    orchestrator = MultiAgentOrchestrator()
    results = orchestrator.batch_analyze(test_emails)
    
    # Summary
    print("\n" + "="*100)
    print("📊 MULTI-AGENT ANALYSIS SUMMARY")
    print("="*100)
    print(f"🛡️ PRESERVE: {len(results['preserve'])} emails")
    print(f"🗑️ DELETE: {len(results['delete'])} emails")
    print(f"👁️ REVIEW: {len(results['review'])} emails")
    print("="*100 + "\n")