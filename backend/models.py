from pydantic import BaseModel, EmailStr

class LoanApplication(BaseModel):
    # Placeholders for future loan application data
    applicant_name: str
    amount: float
    term_months: int

class ReviewDecision(BaseModel):
    decision: str  # e.g. "approved" or "rejected"

class UserSignup(BaseModel):
    email: EmailStr
    password: str
    role: str

class UserSignin(BaseModel):
    email: EmailStr
    password: str

